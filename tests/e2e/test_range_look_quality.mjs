// The Range look's quality guard (client/src/range_look/quality.js) with no WebGL.
import test from "node:test";
import assert from "node:assert/strict";

import { LEVELS, LookQuality, askedLevel, softRenderer } from "../../client/src/range_look/quality.js";

function run(q, dt, frames, t0 = 1e6) {
  let t = t0;
  q.tick(t); // the first interval is a gap (the Range has just come on)
  for (let i = 0; i < frames; i++) {
    t += dt;
    q.tick(t);
  }
  return t;
}

test("the guard starts on Medium and keeps it at 60 frames a second", () => {
  const seen = [];
  const q = new LookQuality((name) => seen.push(name), null);
  assert.equal(q.name, "medium");
  run(q, 16.7, 2000);
  assert.equal(q.name, "medium");
  assert.equal(q.steps, 0);
  assert.deepEqual(seen, ["medium"]);
});

test("slow frames step one level down for each window, and never under Low", () => {
  const q = new LookQuality(() => {}, null, "high");
  let t = run(q, 30, 240);
  assert.equal(q.name, "medium");
  t = run(q, 30, 240, t);
  assert.equal(q.name, "low");
  run(q, 30, 2000, t);
  assert.equal(q.name, "low");
  assert.equal(q.steps, 2);
});

test("a very slow machine does not wait for 240 frames", () => {
  const q = new LookQuality(() => {}, null);
  run(q, 600, 10); // 6 s
  assert.equal(q.name, "low");
});

test("one long interval is a hidden page, three in a row are slow frames", () => {
  const q = new LookQuality(() => {}, null);
  let t = run(q, 16.7, 100);
  t += 60000;
  q.tick(t);
  run(q, 16.7, 500, t);
  assert.equal(q.name, "medium");
  const r = new LookQuality(() => {}, null);
  run(r, 2000, 3);
  assert.equal(r.name, "low");
});

test("a level from the address stays, and a CPU renderer starts on Low", () => {
  assert.equal(askedLevel("?look=high"), "high");
  assert.equal(askedLevel("?x=1&look=off"), "off");
  assert.equal(askedLevel("?look=best"), null);
  const q = new LookQuality(() => {}, "high", "low");
  run(q, 80, 1000);
  assert.equal(q.name, "high");
  assert.equal(new LookQuality(() => {}, null, "low").name, "low");
  const gl = (name) => ({ getExtension: () => ({ UNMASKED_RENDERER_WEBGL: 1 }), getParameter: () => name });
  assert.equal(softRenderer(gl("ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (LLVM 10.0.0)))")), true);
  assert.equal(softRenderer(gl("ANGLE (Apple, ANGLE Metal Renderer: Apple M6, Unspecified Version)")), false);
  assert.equal(softRenderer({ getExtension: () => null }), false);
  assert.ok(LEVELS.low.shadow < LEVELS.medium.shadow);
});
