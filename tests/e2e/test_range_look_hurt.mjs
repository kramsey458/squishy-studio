// The injury of the Range's look (client/src/range_look/hurt.js): its pure parts, with no WebGL.
import test from "node:test";
import assert from "node:assert/strict";

import { HURT, beatOf, cardMayShow, fineHurt, hurtWeights, nearestVert, partLocalTriangles, partTriangles, partVerts, ringOf, seamVerts, TEAR_HOLD, tearReads, HURT_FIND, findRingAt, spotRadius, spotStrength, LIMB_FOLLOW_M, limbFollow } from "../../client/src/range_look/hurt.js";
import { EXT_ID, decodeDetachedLimbsExt } from "../../client/src/protocol.js";
import { ClientState } from "../../client/src/state.js";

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

test("partVerts and partLocalTriangles align 1-to-1 with ascending surface vertex order", () => {
  assert.deepEqual([...partVerts(surf, 5)], [3, 4, 5]);
  const { verts, tris } = partLocalTriangles(idx, idx.length, surf, 5);
  assert.deepEqual([...verts], [3, 4, 5]);
  assert.deepEqual([...tris], [0, 1, 2]);
});

test("EXT_DETACHED_LIMBS decodes and ClientState interpolates real soft-body detached limbs", () => {
  // Build a binary EXT_DETACHED_LIMBS payload for 1 limb (body=0, part=5, n_surf=2)
  const buf = new ArrayBuffer(4 + 32 + 2 * 12);
  const dv = new DataView(buf);
  dv.setUint16(0, 1, true); // n_limbs=1
  dv.setUint16(2, 0, true);
  dv.setUint8(4, 0); // body
  dv.setUint8(5, 5); // part=leg_l
  dv.setUint16(6, 2, true); // n_surf=2
  // seam_end, seam_axis, seam_radius
  dv.setFloat32(8, 1.0, true); dv.setFloat32(12, 2.0, true); dv.setFloat32(16, 0.0, true);
  dv.setFloat32(20, 0.0, true); dv.setFloat32(24, 1.0, true); dv.setFloat32(28, 0.0, true);
  dv.setFloat32(32, 0.045, true);
  // 2 vertex positions: (1, 2, 3) and (4, 5, 6)
  [1, 2, 3, 4, 5, 6].forEach((v, k) => dv.setFloat32(36 + k * 4, v, true));

  const decoded = decodeDetachedLimbsExt(new Uint8Array(buf));
  assert.equal(EXT_ID.DETACHED_LIMBS, 0x0101);
  assert.equal(decoded.length, 1);
  assert.equal(decoded[0].part, 5);
  assert.equal(decoded[0].n_surf, 2);
  assert.ok(Math.abs(decoded[0].seam_radius - 0.045) < 1e-6);
  assert.deepEqual([...decoded[0].pos], [1, 2, 3, 4, 5, 6]);

  // Verify ClientState copies and interpolates detachedLimbs smoothly across snapshots
  const st = new ClientState();
  st.applyHello({ limits: { max_verts: 64, max_tris: 64, max_bodies: 2 }, anchors: [] });
  st.applyTopology({
    flags: 0, topo_epoch: 1, n_verts: 2, n_tris: 0, n_bodies: 1,
    tri: new Uint32Array(0), rest_pos: new Float32Array(6), weld: new Uint32Array(2),
    piece: new Uint16Array(2), body: new Uint8Array(2), part: new Uint8Array(2), tri_material: new Uint8Array(0),
  });
  const baseSnap = {
    flags: 0, frame: 1, topo_epoch: 1, last_input_seq: 0, sim_time: 0.0, server_time: 0.0,
    time_scale: 1, frame_ms: 1, gravity: [0, -9.81, 0], n_verts: 2, substeps: 5,
    bodies: [], pos: new Float32Array(6), anchors: new Float32Array(0), props: [], markers: [], events: [],
    detached_limbs: decoded,
  };
  st.applySnapshot(baseSnap, 100);
  const nextLimb = [{ ...decoded[0], seam_end: [3, 4, 0], pos: Float32Array.from([3, 4, 5, 6, 7, 8]) }];
  st.applySnapshot({ ...baseSnap, frame: 2, sim_time: 0.02, server_time: 0.02, detached_limbs: nextLimb }, 120);
  const sampled = st.sampleFrame(130); // alpha = 0.5
  assert.equal(sampled.detachedLimbs.length, 1);
  assert.ok(Math.abs(sampled.detachedLimbs[0].pos[0] - 2.0) < 1e-5);
  assert.ok(Math.abs(sampled.detachedLimbs[0].seam_end[0] - 2.0) < 1e-5);
});

test("the hold of a tear waits for a frame that reads as a tear", () => {
  const T = TEAR_HOLD;
  // The limb is not its own body yet, or it is still at the stump: wait
  assert.equal(tearReads({ age: 0.07, pending: 1, gaps: [] }), "wait");
  assert.equal(tearReads({ age: 0.15, pending: 0, gaps: [0.03] }), "wait");
  // Apart, but too soon after the break: wait
  assert.equal(tearReads({ age: 0.5 * T.minS, pending: 0, gaps: [0.3] }), "wait");
  // Apart at a barrier, long after the launcher let him go: hold
  assert.equal(tearReads({ age: 0.15, pending: 0, gaps: [0.02, T.gapM + 0.01], free: 0.5 }), "hold");
  // Apart at the launcher: he is still flat and pale from its push: wait, then hold
  assert.equal(tearReads({ age: 0.15, pending: 0, gaps: [0.3], free: 0.2 }), "wait");
  assert.equal(tearReads({ age: 0.3, pending: 0, gaps: [0.3], free: T.freeS + 0.01 }), "hold");
  // The hold at a launcher has its time before the last moment
  assert.ok(T.freeS < T.lastS - 0.1);
  // Too late: no hold far from its hit
  assert.equal(tearReads({ age: T.lastS + 0.01, pending: 0, gaps: [0.3], free: 1 }), "skip");
  assert.equal(tearReads({ age: T.lastS + 0.01, pending: 1, gaps: [] }), "skip");
});

test("the ring finds a hurt Boop at rest when he is small in the frame", () => {
  const F = HURT_FIND;
  // In the close play view he is large: no ring
  assert.equal(findRingAt(1, 1).alpha, 0);
  // In a wide view the ring is full and has the page's size (the view's zoom)
  const wide = findRingAt(2, 1);
  assert.ok(Math.abs(wide.alpha - F.ringA) < 1e-9);
  assert.ok(Math.abs(wide.scale - 2) < 1e-9);
  // It closes on him: larger and fainter at the start of its way in
  const start = findRingAt(2, 0.2);
  assert.ok(start.scale > wide.scale && start.alpha < wide.alpha && start.alpha > 0);
  assert.equal(findRingAt(2, 0).alpha, 0);
  // Between the two zooms it comes in step by step
  const mid = findRingAt(0.5 * (F.fromZoom + F.fullZoom), 1).alpha;
  assert.ok(mid > 0 && mid < F.ringA);
});

test("the spotlight's lit place ends at the ring, and is never smaller than Boop", () => {
  const F = HURT_FIND;
  // A wide view (20 m by 11.25 m): the ring is 0.6 m in radius there, and the place ends just outside it
  const wide = spotRadius({ w: 20, h: 11.25 });
  assert.ok(Math.abs(wide - (F.spotRing * 0.6) / 11.25) < 1e-9);
  // The play view (10 m): the ring would be smaller than he is, so the least size holds
  const close = spotRadius({ w: 10, h: 5.625 });
  assert.ok(Math.abs(close - (F.spotRing * F.spotM) / 5.625) < 1e-9);
  // On the page the place has one size from the ring's own zoom on
  assert.ok(Math.abs(spotRadius({ w: 30, h: 16.875 }) - wide) < 1e-9);
  assert.ok(spotRadius(null) > 0);
  assert.ok(F.spot > 0.2 && F.spot < 0.6);
  // Full when he is in the picture, and gone when the player pans away from him
  assert.ok(Math.abs(spotStrength(0, 0, 1) - F.spot) < 1e-9);
  assert.ok(Math.abs(spotStrength(0.8, -0.3, 1) - F.spot) < 1e-9);
  assert.ok(spotStrength(0.95, 0, 1) > 0 && spotStrength(0.95, 0, 1) < F.spot);
  assert.equal(spotStrength(1.2, 0, 1), 0);
  assert.equal(spotStrength(0, -1.4, 1), 0);
  assert.equal(spotStrength(0, 0, 0), 0);
});

test("a lost limb takes his drawn matrix at the tear and lies at its true place far from him", () => {
  assert.equal(limbFollow(0), 1); // at the tear: one picture with the stump
  assert.ok(limbFollow(0.05) > 0.95);
  assert.equal(limbFollow(LIMB_FOLLOW_M), 0.5);
  assert.ok(limbFollow(30) < 0.005); // far from him: the world's own place
  assert.equal(limbFollow(-1), 1);
  assert.equal(limbFollow(NaN), 1);
  // The drawn distance grows with the true distance, also for a picture of him 14 times his size.
  // ``r0``: how far from his centre the limb was at the tear
  for (const gain of [1, 1.75, 4.9, 8, 12.3, 14]) {
    for (const r0 of [0, 0.12, 0.25]) {
      let last = -1;
      for (let r = r0; r <= 40; r += 0.02) {
        const drawn = r * (1 + (gain - 1) * limbFollow(r - r0));
        assert.ok(drawn >= last, `gain ${gain} from ${r0} at ${r}`);
        last = drawn;
      }
    }
  }
});
