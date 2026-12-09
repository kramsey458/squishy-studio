/**
 * A new look's first frame builds its shader programs in the background (client/src/shader_warm.js):
 * the frame's draws become build requests, and the page draws at once when nothing is new.
 * Run: node tests/e2e/test_shader_warm.mjs
 */
import test from "node:test";
import assert from "node:assert/strict";
import { warmFrame } from "../../client/src/shader_warm.js";

function fakeRenderer({ parallel = true } = {}) {
  const r = {
    draws: 0,
    asked: [],
    resolvers: [],
    info: { programs: [] },
    extensions: { has: (name) => parallel && name === "KHR_parallel_shader_compile" },
  };
  r.render = function render() {
    r.draws += 1;
  };
  r.compileAsync = (scene, camera) => {
    r.asked.push([scene, camera]);
    for (const p of scene.newPrograms || []) r.info.programs.push(p);
    return new Promise((resolve) => r.resolvers.push(resolve));
  };
  return r;
}

test("the draws of a new look's frame become build requests, and the wait ends when they are built", async () => {
  const r = fakeRenderer();
  const draw = r.render;
  const world = { newPrograms: ["world"] };
  const grade = { newPrograms: ["grade"] };
  const wait = warmFrame(r, () => {
    r.render(world, "cam");
    r.render(grade, "quad");
  });
  assert.ok(wait instanceof Promise);
  assert.equal(r.draws, 0, "nothing is drawn while the programs build");
  assert.deepEqual(r.asked, [[world, "cam"], [grade, "quad"]]);
  assert.equal(r.render, draw, "the renderer draws again after the warm frame");
  let done = false;
  wait.then(() => (done = true));
  r.resolvers[0]();
  await new Promise((res) => setTimeout(res, 5));
  assert.equal(done, false, "one program is still building");
  r.resolvers[1]();
  await wait;
  assert.equal(done, true);
});

test("a frame with no new program draws at once", () => {
  const r = fakeRenderer();
  r.info.programs.push("room");
  const wait = warmFrame(r, () => r.render({ newPrograms: [] }, "cam"));
  assert.equal(wait, null);
  assert.equal(r.draws, 0);
  r.render();
  assert.equal(r.draws, 1);
});

test("a GPU with no background build draws at once (the old way)", () => {
  const r = fakeRenderer({ parallel: false });
  let ran = false;
  const wait = warmFrame(r, () => (ran = true));
  assert.equal(wait, null);
  assert.equal(ran, false);
});

test("an error in the frame gives the renderer its draw back", () => {
  const r = fakeRenderer();
  const draw = r.render;
  assert.throws(() =>
    warmFrame(r, () => {
      throw new Error("look");
    })
  );
  assert.equal(r.render, draw);
});

test("the wait ends after each new program read its first use back; a dropped program is skipped", async () => {
  const r = fakeRenderer();
  const read = [];
  const prog = (name) => ({
    name,
    getUniforms: () => read.push(`${name}:u`),
    getAttributes: () => read.push(`${name}:a`),
  });
  const world = prog("world");
  const grade = prog("grade");
  const gone = prog("gone");
  const wait = warmFrame(r, () => r.render({ newPrograms: [world, gone, grade] }, "cam"));
  r.info.programs.splice(r.info.programs.indexOf(gone), 1); // the renderer dropped it
  assert.deepEqual(read, [], "nothing reads back before the programs are built");
  r.resolvers[0]();
  await wait;
  assert.deepEqual(read, ["world:u", "world:a", "grade:u", "grade:a"]);
});
