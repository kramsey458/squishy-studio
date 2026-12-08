// The injury of the Range's look (client/src/range_look/hurt.js): its pure parts, with no WebGL.
import test from "node:test";
import assert from "node:assert/strict";

import { HURT, beatOf, cardMayShow, fineHurt, hurtWeights, nearestVert, partTriangles, ringOf, seamVerts } from "../../client/src/range_look/hurt.js";

// A strip of 6 vertices along x: 0, 1, 2 are the trunk (part 1) and 3, 4, 5 a leg (part 5)
const pos = Float32Array.from([0, 0, 0, 0.1, 0, 0, 0.2, 0, 0, 0.3, 0, 0, 0.4, 0, 0, 0.5, 0, 0]);
const surf = Uint8Array.from([1, 1, 1, 5, 5, 5]);
const idx = Uint32Array.from([0, 1, 2, 1, 2, 3, 2, 3, 4, 3, 4, 5]);

test("a knock-out and a torn limb hold the picture, a survived hit does not", () => {
  assert.ok(beatOf("ko", 1.2).hold > 0);
  assert.ok(beatOf("pop", 1.1).hold > 0);
  const soft = beatOf("near", HURT.nearFrom);
  const hard = beatOf("near", 0.98);
  assert.equal(soft.hold, 0);
  assert.equal(hard.hold, 0);
  // The harder the survived hit, the nearer to the full beat, and never as strong as a break
  assert.ok(hard.gain > soft.gain && hard.globs > soft.globs && hard.flash > soft.flash);
  assert.ok(hard.gain < beatOf("ko", 1).gain && hard.globs < beatOf("ko", 1).globs);
});

test("the bruise is darkest at the place and a vertex keeps its darker value", () => {
  const out = new Float32Array(12);
  const best = hurtWeights(pos, 6, [0.1, 0, 0], 0.15, 1, out);
  assert.ok(Math.abs(best - 1) < 1e-6);
  assert.ok(Math.abs(out[2] - 1) < 1e-6);
  assert.ok(out[0] > 0 && out[0] < 1 && Math.abs(out[4] - out[0]) < 1e-5);
  assert.equal(out[6], 0); // 0.2 m away: outside the radius
  hurtWeights(pos, 6, [0.1, 0, 0], 0.15, 0.4, out); // a weaker hit at the same place changes nothing
  assert.ok(Math.abs(out[2] - 1) < 1e-6);
  assert.equal(hurtWeights(pos, 6, [9, 9, 9], 0.15, 1, out), 0);
  assert.equal(out[1], 0); // the "gone" flag is not touched
});

test("the nearest skin of a part", () => {
  assert.equal(nearestVert(pos, 6, [0.05, 1, 0], surf, 5), 3);
  assert.equal(nearestVert(pos, 6, [0.05, 1, 0], surf, -1), 0);
  assert.equal(nearestVert(pos, 6, [0, 0, 0], surf, 3), -1);
});

test("a limb's own triangles, and the seam that joins it to the body", () => {
  assert.deepEqual([...partTriangles(idx, idx.length, surf, 5)], [3, 4, 5]);
  assert.deepEqual([...partTriangles(idx, idx.length, surf, 1)], [0, 1, 2]);
  assert.deepEqual([...seamVerts(idx, idx.length, surf, 5)].sort(), [1, 2, 3, 4]);
  const ring = ringOf(pos, seamVerts(idx, idx.length, surf, 5));
  assert.ok(Math.abs(ring[0] - 0.25) < 1e-6 && ring[3] > 0);
  assert.deepEqual(ringOf(pos, new Uint32Array(0)), [0, 0, 0, 0]);
});

test("the fine skin takes the coarse skin's values through its tetrahedra", () => {
  const coarse = Float32Array.from([1, 0, 0, 0, 0, 1, 0, 1]);
  const tv = Float32Array.from([0, 1, 2, 3, 2, 3, 99, 0]);
  const tb = Float32Array.from([0.5, 0.5, 0, 0, 0.5, 0.5, 0.5, 0]);
  const out = fineHurt(tv, tb, 2, coarse, 4, new Float32Array(4));
  assert.ok(Math.abs(out[0] - 0.5) < 1e-6 && out[1] === 0);
  assert.ok(out[2] === 0 && Math.abs(out[3] - 1) < 1e-6); // a vertex index out of range has no say
  // The fine skin names the body's vertices: body vertex 5 is skin vertex 0, body vertex 7 is inside him
  const toSurf = Int32Array.from([-1, -1, -1, -1, -1, 0, 1, -1]);
  const tv2 = Float32Array.from([5, 6, 7, 0]);
  const tb2 = Float32Array.from([0.25, 0.25, 0.5, 0]);
  const out2 = fineHurt(tv2, tb2, 1, coarse, 4, new Float32Array(2), toSurf);
  assert.ok(Math.abs(out2[0] - 0.5) < 1e-6 && out2[1] === 0); // the half of skin vertex 0 and of skin vertex 1
});

test("the card waits until Boop rests, but not for ever", () => {
  assert.equal(cardMayShow(0.5, 5), false); // never at once
  assert.equal(cardMayShow(HURT.cardMinS + 0.1, 0), false); // he still moves
  assert.equal(cardMayShow(HURT.cardMinS + 0.1, HURT.cardRestS), true);
  assert.equal(cardMayShow(HURT.cardMaxS, 0), true);
  assert.equal(cardMayShow(HURT.cardMaxS, 0, 1), true); // he only slides
  assert.equal(cardMayShow(HURT.cardMaxS + 3, 0, 20), false); // a limp body that still flies: no card over it
  assert.equal(cardMayShow(HURT.cardLastS, 0, 20), true); // but not for ever
});
