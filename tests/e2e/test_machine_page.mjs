// His machine on the page (machine-2): the platform rules of the ghost, the tray, and the pan
// along his machine after a run. node tests/e2e/test_machine_page.mjs
import test from "node:test";
import assert from "node:assert/strict";

import { deckUnder, pieceFits, ridersOf, spotFor, trayModel } from "../../client/src/machine_logic.js";
import { MachineTour, TOUR } from "../../client/src/machine_tour.js";

// The pieces as the server sends them (server/machine.py PIECES, hello_json)
const HELLO = {
  order: ["kicker", "spring", "deck", "pump", "tube", "whirler"],
  pieces: {
    kicker: { name: "Bounce pad", where: "ground", half_x: 0.9 },
    spring: { name: "Spring", where: "ground", half_x: 0.6 },
    deck: { name: "Platform", where: "deck", half_x: 4.0 },
    pump: { name: "Pump", where: "ground", half_x: 0.9, strange: true },
    tube: { name: "Tube", where: "air", half_x: 2.0, strange: true },
    whirler: { name: "Whirler", where: "air", half_x: 1.2, strange: true },
  },
  build_from: 2.5,
  air_min_h: 1.6,
  gap: 0.2,
  air_gap: 2.2,
  deck: { half: 4, thick: 0.35, min_h: 2, clear: 1.8, gap: 0.3, air_clear: 1.2 },
};

test("a ground piece over a platform stands on it, and up high with no platform it does not fit", () => {
  const deck = { id: 1, key: "deck", x: 30, h: 4 };
  const scene = { length: 150, ceiling: 25, pieces: [deck] };
  assert.equal(pieceFits(HELLO, scene, "kicker", 31, 4), true);
  assert.equal(pieceFits(HELLO, scene, "kicker", 50, 4), false, "no platform under it");
  assert.equal(pieceFits(HELLO, scene, "deck", 31, 1.0), false, "a platform too low to pass under");
  assert.equal(pieceFits(HELLO, scene, "deck", 33, 5), false, "too near another platform");
  // The pointer a little over the platform: the ghost goes on its top, inside its ends
  const s = spotFor(HELLO, scene, "kicker", 34.1, 5.2);
  assert.deepEqual([s.h, s.ok], [4, true]);
  assert.equal(s.x, 33.1, "kept on the platform");
  // A platform snaps to 25 cm, so platforms line up
  assert.equal(spotFor(HELLO, scene, "deck", 60, 6.1).h, 6);
  const k = { id: 2, key: "kicker", x: 31, h: 4 };
  assert.deepEqual(ridersOf(HELLO, [deck, k], deck).map((p) => p.id), [2]);
  assert.equal(deckUnder(HELLO, [deck, k], 31, 4, 0.9)?.id, 1);
});

test("the tray shows his pieces, then the two cheapest in the Shop, and a count of the rest", () => {
  const scene = {
    length: 60,
    pieces: [],
    own: { kicker: { count: 1, mk: 0 }, spring: { count: 1 }, deck: { count: 0, price: 45 }, pump: { count: 0, price: 180 }, tube: { count: 0, price: 480 }, whirler: { count: 0, price: 600 } },
  };
  const m = trayModel(HELLO, scene);
  assert.deepEqual(m.tiles.map((t) => [t.key, t.shop]), [["kicker", false], ["spring", false], ["deck", true], ["pump", true]]);
  assert.equal(m.more, 2);
});

test("the pan along his machine is smooth, shows the trace as it goes, and needs no pan for a short flight", () => {
  const home = { cx: 20, cy: 10, w: 40, h: 22.5, topM: 2 };
  const pts = [];
  for (let d = 0; d <= 600; d += 5) pts.push([d, Math.max(0, 0.4 * d - 0.0007 * d * d)]);
  const tour = new MachineTour();
  assert.equal(tour.start({ pts: [[0, 0], [20, 4], [45, 0]], end: 45 }, 0, 0, home, home), false, "in one view: no pan");
  assert.equal(tour.active, false);
  const from = { cx: 640, cy: 10, w: 60, h: 33.75, topM: 3 };
  assert.equal(tour.start({ pts, end: 640 }, 0, 0, from, home), true);
  assert.ok(tour.length > 2 && tour.length < 15, `a short pan: ${tour.length} s`);
  let prev = null;
  let last = -Infinity;
  let fastest = 0;
  let n = 0;
  while (tour.active) {
    const f = tour.step(1 / 60);
    n += 1;
    for (const k of ["cx", "cy", "w", "h"]) assert.ok(Number.isFinite(f[k]));
    if (prev) fastest = Math.max(fastest, (Math.abs(f.cx - prev.cx) / f.w) * 60);
    if (tour.active) {
      assert.ok(tour.revealX >= last - 1e-9, "the trace only grows");
      last = tour.revealX;
    }
    prev = f;
    assert.ok(n < 60 * 20);
  }
  assert.ok(fastest < 2.5, `no whip: at most ${fastest.toFixed(2)} view widths a second`);
  assert.ok(Math.abs(prev.cx - (640 + (0.5 - TOUR.endFrac) * prev.w)) < 1e-6, "it ends on his rest place");
  assert.equal(tour.revealX, Infinity, "then the whole trace shows");
  // A skip ends it at once
  tour.start({ pts, end: 640 }, 0, 0, from, home);
  tour.stop();
  assert.equal(tour.active, false);
  assert.equal(tour.step(1 / 60), null);
});

// The breakables on his track (wreck-track-1): drawn by their blocks, picked by their height, and
// only the blast barrels have a push arrow
test("a breakable is picked by its height, and only the barrels show a push arrow", async () => {
  const { hasArrow, pieceAt, pushArrow } = await import("../../client/src/machine_logic.js");
  const shape = (h) => ({ w: 1, h, blocks: [["glass", 0, h / 2, 0.4, h / 2]] });
  const hello = {
    ...HELLO,
    pieces: {
      ...HELLO.pieces,
      w_glass: { name: "Glass wall", where: "ground", half_x: 0.4, wreck: { kind: "wall", mk: [shape(1.8), shape(2.7), shape(3.6)], top: 3.6, kick: [0, 0, 0], kick_deg: 35 } },
      w_barrels: { name: "Blast barrels", where: "ground", half_x: 1.0, wreck: { kind: "barrels", mk: [shape(1.4)], top: 1.4, kick: [12, 17, 24], kick_deg: 35 } },
    },
  };
  const pieces = [{ id: 1, key: "w_glass", x: 20, h: 0 }];
  assert.equal(pieceAt(hello, pieces, 20.1, 3.2)?.id, 1); // (a pad's height is 1.3 m: a tall wall is picked higher)
  assert.equal(pieceAt(hello, pieces, 20.1, 4.2), null);
  assert.equal(hasArrow(hello, "w_glass"), false);
  assert.equal(hasArrow(hello, "w_barrels"), true);
  assert.equal(hasArrow(hello, "deck"), false);
  assert.equal(hasArrow(hello, "kicker"), true);
  const a0 = pushArrow(hello, "w_barrels", 0, 0);
  const a2 = pushArrow(hello, "w_barrels", 0, 2);
  assert.ok(Math.abs(Math.atan2(a0.dy, a0.dx) - (35 * Math.PI) / 180) < 1e-9 && a2.len > a0.len);
});

test("on his track the wreck part of the card says what the smash paid, with no yard bar", async () => {
  const { wreckCardModel, wreckLine } = await import("../../client/src/wreck_card.js");
  const run = {
    wreck: { track: true, share: 0.4, mats: [{ mat: "glass", broke: 7, fell: 0 }, { mat: "barrel", broke: 3, fell: 0 }], chain: ["Blast barrels", "Glass wall"], boop_hits: 2 },
    pay: { lines: [{ kind: "distance", cents: 1400 }, { kind: "wreck", cents: 2000 }, { kind: "chain", cents: 500 }, { kind: "combo", cents: 300 }] },
  };
  const m = wreckCardModel(run);
  assert.equal(m.track, true);
  assert.equal(m.shareText, "Smashed");
  assert.equal(m.cents, 2000);
  assert.deepEqual(m.mats.map((c) => c.text), ["Glass: 7 broke", "Barrels: 3 broke"]);
  assert.equal(m.chain.cents, 500);
  assert.equal(wreckLine(run, "field"), null); // the card keeps its distance line
  assert.equal(wreckCardModel({ wreck: { ...run.wreck, share: 0, mats: [] }, pay: { lines: [] } }).shareText, "Nothing smashed");
});
