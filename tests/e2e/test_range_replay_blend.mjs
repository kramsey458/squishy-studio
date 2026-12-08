/**
 * The Range replay blends Boop between its recorded frames (client/src/range_replay.js sample):
 * at half speed on a fast screen (164 Hz) each recorded pose held for 2 or more drawn frames, then
 * jumped. Run: node tests/e2e/test_range_replay_blend.mjs
 */
import test from "node:test";
import assert from "node:assert/strict";
import { RangeReplay } from "../../client/src/range_replay.js";

function clipAt60Hz() {
  const rep = new RangeReplay({ windowS: 2.0, rate: 0.5 });
  rep.beginRun();
  for (let i = 0; i <= 150; i++) {
    const t = i / 60;
    rep.record(t, {
      frame: i,
      pos: Float32Array.from([t, 0.5, 0, t + 0.1, 0.6, 0]),
      anchors: Float32Array.from([t, 0.7, 0]),
      nAnchors: 1,
      bodies: [],
      slabs: i >= 100 ? [{ id: 1, mat_id: 3, mat: "brick", flags: 0, pos: [10 + i, 1, 0], half: [0.1, 0.2, 0.2], quat: [0, 0, 0, 1], fold_rad: 0 }] : [],
    });
  }
  rep.freeze();
  return rep;
}

test("the replay moves Boop in each drawn frame of a 164 Hz screen", () => {
  const rep = clipAt60Hz();
  assert.equal(rep.start(1000), true);
  const xs = [];
  for (let ms = 1000; ms < 1000 + 2000; ms += 1000 / 164) {
    const out = rep.sample(ms);
    xs.push(out.frame.pos[0]);
  }
  let still = 0;
  for (let k = 1; k < xs.length; k++) if (Math.abs(xs[k] - xs[k - 1]) < 1e-6) still++;
  assert.ok(still <= 1, `${still} of ${xs.length - 1} drawn frames held the same pose`);
  // The blend keeps the clip's time: at 0.5x, 1.0 s of wall time shows 0.5 s of the clip
  const t0 = rep.clip[0].tSec;
  rep.start(1000); // the cursor only goes forward: play again from the start
  const mid = rep.sample(2000);
  assert.ok(Math.abs(mid.frame.pos[0] - (t0 + 0.5)) < 1e-4, `pos ${mid.frame.pos[0]} vs ${t0 + 0.5}`);
  assert.ok(Math.abs(mid.frame.anchors[0] - (t0 + 0.5)) < 1e-4);
});

test("the replay keeps slabs frame for frame and ends on the last recorded pose", () => {
  const rep = clipAt60Hz();
  rep.start(0);
  const end = rep.sample(10000);
  assert.equal(end.finished, true);
  const last = rep.clip[rep.clip.length - 1];
  assert.deepEqual(Array.from(end.frame.pos), Array.from(last.pos));
  assert.equal(end.frame.slabs, last.slabs);
});
