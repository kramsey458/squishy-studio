// The toy box's rules in the page (client/src/toybox_logic.js): where a toy may stand, the snap
// of the ghost, the tray's model and the pick of a placed toy. The server owns the same rules
// (server/toybox.py, tests/server/test_toybox.py): the numbers here are stage 1's.
import test from "node:test";
import assert from "node:assert/strict";

import { TOY_FALLBACK, toyAt, toyFits, toyLeft, toySpot, trayModel } from "../../client/src/toybox_logic.js";
import { toyShape } from "../../client/src/toybox_view.js";

const BOX = TOY_FALLBACK;
// Stage 1 (server/toybox.py build_rules("s1")): the launcher, the door and the foam
const S1 = { slots: 2, no_place: [[-3, 1.6], [7.65, 8.35], [12.25, 12.95]], x_min: 1.6, x_max: 11.4, pieces: [], pack: [], owned: { fan: 2, pad: 2, mattress: 2 } };

test("a toy stands on the course, out of each no-place span and of the other toys", () => {
  assert.equal(toyFits(BOX, S1, "fan", 4.0), true);
  assert.equal(toyFits(BOX, S1, "fan", 8.0), false); // the door
  assert.equal(toyFits(BOX, S1, "fan", 1.0), false); // the launcher
  assert.equal(toyFits(BOX, S1, "mattress", 11.0), false); // past the end
  assert.equal(toyFits(BOX, S1, "pad", 4.0, [{ toy: "fan", x: 4.5 }]), false);
  assert.equal(toyFits(BOX, S1, "pad", 6.5, [{ toy: "fan", x: 4.0 }]), true);
  assert.equal(toyFits(BOX, S1, "rocket", 4.0), false);
  assert.equal(toyFits(BOX, null, "fan", 4.0), false);
});

test("the ghost snaps to the nearest floor where the toy fits, else it shows red at the pointer", () => {
  const near = toySpot(BOX, S1, "pad", 7.3); // the pad's end in the door's span: it slides back
  assert.equal(near.ok, true);
  assert.ok(near.x <= 7.65 - 0.62 + 1e-6 && near.x > 6.4);
  const bad = toySpot(BOX, S1, "fan", 8.0);
  assert.equal(bad.ok, false);
  assert.equal(bad.x, 8.0);
  const mm = toySpot(BOX, S1, "fan", 4.12345);
  assert.equal(mm.x, 4.123); // the millimetre, as the server keeps it
});

test("the tray counts each toy and the free spots", () => {
  const build = { ...S1, pieces: [{ id: 1, toy: "fan", x: 4 }] };
  assert.equal(toyLeft(BOX, build, "fan"), 1);
  const m = trayModel(BOX, build);
  assert.equal(m.used, 1);
  assert.equal(m.free, 1);
  assert.deepEqual(
    m.tiles.map((t) => [t.key, t.left, t.ok]),
    [
      ["fan", 1, true],
      ["pad", 2, true],
      ["mattress", 2, true],
    ]
  );
  const full = trayModel(BOX, { ...S1, pieces: [{ id: 1, toy: "fan", x: 4 }, { id: 2, toy: "pad", x: 6.5 }] });
  assert.equal(full.free, 0);
  assert.ok(full.tiles.every((t) => !t.ok)); // no spot left: each tile waits
  assert.equal(trayModel(BOX, { ...S1, slots: 0 }).on, false); // the Field: no tray
});

test("a press picks the placed toy under it", () => {
  const pieces = [
    { id: 1, toy: "fan", x: 4 },
    { id: 2, toy: "pad", x: 6.5 },
  ];
  assert.equal(toyAt(BOX, pieces, 4.5, 0.3)?.id, 1);
  assert.equal(toyAt(BOX, pieces, 6.8, 0.5)?.id, 2);
  assert.equal(toyAt(BOX, pieces, 9.0, 0.3), null);
  assert.equal(toyAt(BOX, pieces, 4.0, 3.0), null); // high in the fan's air: not the toy
});

test("each toy's shape follows its physics", () => {
  const pad = toyShape("pad", { range: { length: 1.3, angle: -0.5, low: 0.04 } });
  assert.ok(Math.abs(pad.tall - (0.04 + 1.3 * Math.sin(0.5))) < 1e-9); // the tall end faces the launcher
  const mat = toyShape("mattress", { range: { length: 2.4, core_y: -0.1, soft: 0.38 } });
  assert.ok(Math.abs(mat.top - 0.48) < 1e-9);
  assert.deepEqual(toyShape("fan", { range: { radius: 1.4, height: 7 } }), { radius: 1.4, height: 7 });
});
