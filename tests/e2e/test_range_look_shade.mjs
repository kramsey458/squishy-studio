// The soft shade under Boop in the Range's look (client/src/range_look/boop.js) with no WebGL.
import test from "node:test";
import assert from "node:assert/strict";

import { shadeFor, supportUnder } from "../../client/src/range_look/boop.js";

test("the shade is darkest at the contact and is gone high over the ground", () => {
  const touch = shadeFor(0);
  const mid = shadeFor(1.0);
  const high = shadeFor(3.0);
  assert.ok(touch.a > 0.4);
  assert.ok(mid.a < touch.a && mid.a > 0);
  assert.equal(high.a, 0);
  assert.ok(mid.r > touch.r && high.r >= mid.r);
  assert.equal(shadeFor(-0.2).a, touch.a); // he sinks a little into a pad: no more than the contact
  assert.equal(shadeFor(NaN).a, touch.a);
});

test("the shade lies on the highest thing under Boop, never on a thing over him", () => {
  const tops = [
    { x0: -1.6, x1: 0.6, y: 3.1 }, // a launch ledge
    { x0: 4, x1: 18, y: 4.5 }, // a ceiling
    { x0: 10.5, x1: 13.5, y: 0.07 }, // a pad
  ];
  assert.equal(supportUnder(tops, 0, 3.3, 0), 3.1); // on the ledge
  assert.equal(supportUnder(tops, 2, 3.3, 0), 0); // past the ledge: the floor
  assert.equal(supportUnder(tops, 8, 2.0, 0), 0); // under the ceiling: the floor
  assert.equal(supportUnder(tops, 12, 0.3, 0), 0.07); // over the pad
  assert.equal(supportUnder(tops, 8, 5.0, 0), 4.5); // over the ceiling
  assert.equal(supportUnder(null, 1, 1, -0.5), -0.5);
});
