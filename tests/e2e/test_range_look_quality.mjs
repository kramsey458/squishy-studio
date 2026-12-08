// The Range look's quality guard (client/src/range_look/quality.js) with no WebGL.
import test from "node:test";
import assert from "node:assert/strict";

import { CHOICES, LEVELS, LookQuality, SOFT_CORES, askedLevel, levelFor, softCapable, softRenderer, storedChoice } from "../../client/src/range_look/quality.js";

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
  const q = new LookQuality(() => {}, null);
  q.set("high", false);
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

test("a level from the address stays, and a CPU renderer is known by its name", () => {
  assert.equal(askedLevel("?look=high"), "high");
  assert.equal(askedLevel("?x=1&look=off"), "off");
  assert.equal(askedLevel("?look=best"), null);
  const q = new LookQuality(() => {}, "high");
  run(q, 80, 1000);
  assert.equal(q.name, "high");
  const gl = (name) => ({ getExtension: () => ({ UNMASKED_RENDERER_WEBGL: 1 }), getParameter: () => name });
  assert.equal(softRenderer(gl("ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (LLVM 10.0.0)))")), true);
  assert.equal(softRenderer(gl("ANGLE (Apple, ANGLE Metal Renderer: Apple M6, Unspecified Version)")), false);
  assert.equal(softRenderer({ getExtension: () => null }), false);
  assert.ok(LEVELS.low.shadow < LEVELS.medium.shadow);
});

function fakeStore(init = {}) {
  const m = new Map(Object.entries(init));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), map: m };
}

test("the start's measure picks the level of Auto", () => {
  assert.equal(levelFor(3.3), "high");
  assert.equal(levelFor(4.0), "high");
  assert.equal(levelFor(7), "medium");
  assert.equal(levelFor(12), "medium");
  assert.equal(levelFor(12.1), "low");
  assert.equal(levelFor(0), "medium");
  const q = new LookQuality(() => {}, null, null);
  assert.equal(q.choice, "auto");
  assert.equal(q.wantsMeasure, true);
  q.measured(20);
  assert.equal(q.name, "low");
  assert.equal(q.fixed, false);
  assert.equal(q.wantsMeasure, false);
});

test("a level from Settings stays, is kept, and Auto comes back to the measured level", () => {
  const store = fakeStore();
  const seen = [];
  const q = new LookQuality(() => {}, null, null);
  q.onChange = () => seen.push(q.name);
  q.measured(3);
  assert.equal(q.name, "high");
  assert.equal(q.choose("low", store), true);
  assert.equal(q.name, "low");
  assert.equal(q.fixed, true);
  assert.equal(storedChoice(store), "low");
  run(q, 2, 1000);
  assert.equal(q.name, "low");
  assert.equal(q.choose("auto", store), true);
  assert.equal(q.name, "high");
  assert.equal(q.fixed, false);
  assert.equal(storedChoice(store), "auto");
  assert.equal(q.choose("best", store), false);
  assert.deepEqual(seen, ["high", "low", "high"]);
  assert.deepEqual([...CHOICES], ["auto", "low", "medium", "high"]);
});

test("the kept choice is the start, and the address goes before it", () => {
  const kept = new LookQuality(() => {}, null, "high");
  assert.equal(kept.name, "high");
  assert.equal(kept.fixed, true);
  assert.equal(kept.wantsMeasure, false);
  const asked = new LookQuality(() => {}, "low", "high");
  assert.equal(asked.name, "low");
  const auto = new LookQuality(() => {}, null, "auto");
  assert.equal(auto.name, "medium");
  assert.equal(auto.wantsMeasure, true);
  assert.equal(storedChoice(fakeStore({ "squishy.range.look": "nonsense" })), null);
  assert.equal(storedChoice(null), null);
});

test("a CPU renderer has its own level: Auto gives it with no measure, and a choice still holds", () => {
  const seen = [];
  const q = new LookQuality((name, lv) => seen.push([name, lv.shadow, lv.samples]), null, null, true);
  assert.equal(q.name, "soft");
  assert.equal(q.choice, "auto");
  assert.equal(q.wantsMeasure, false);
  assert.deepEqual(seen, [["soft", 0, 0]]);
  run(q, 200, 400); // slow frames: no level under it
  assert.equal(q.name, "soft");
  const store = fakeStore();
  assert.equal(q.choose("low", store), true);
  assert.equal(q.name, "low");
  assert.equal(q.choose("auto", store), true);
  assert.equal(q.name, "soft");
  assert.equal(askedLevel("?look=soft"), "soft");
  const asked = new LookQuality(() => {}, "soft", "high", false);
  assert.equal(asked.name, "soft");
  assert.equal(asked.choice, "auto");
  assert.ok(!CHOICES.includes("soft"));
  assert.ok(LEVELS.soft.scale < 1 && LEVELS.soft.bake);
  assert.equal(softCapable(SOFT_CORES), true);
  assert.equal(softCapable(SOFT_CORES - 1), false);
  assert.equal(softCapable(null), false); // no count known: the old look
});
