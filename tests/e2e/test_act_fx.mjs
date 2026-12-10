// Boop's acts on his body: the decode of the snapshot extension (client/src/protocol.js
// decodeRangeActsExt) and the levels and sounds that the page makes of it (client/src/act_fx.js).
// Run: node --test tests/e2e/test_act_fx.mjs
import assert from "node:assert/strict";
import test from "node:test";

import { ACT_FX, ActFx, farActs } from "../../client/src/act_fx.js";
import { EXT_ID, FAR_FLAG, decodeRangeActsExt } from "../../client/src/protocol.js";

const DT = 1 / 60;
const acts = (o = {}) => ({ curl: 0, brace: 0, pop: 0, store: 0, ball: false, curlKey: false, braceKey: false, pops: 0, power: 0, ...o });

function run(fx, row, frames) {
  const seen = { ready: 0, kick: 0 };
  for (let i = 0; i < frames; i++) {
    const out = fx.step(row, DT);
    if (out.ready) seen.ready += 1;
    if (out.kick > 0) seen.kick = out.kick;
  }
  return seen;
}

test("the extension decodes to levels, flags and the count of pops", () => {
  assert.equal(EXT_ID.RANGE_ACTS, 0x0104);
  const d = decodeRangeActsExt(new Uint8Array([255, 0, 128, 51, 0b011, 7, 204, 0]));
  assert.equal(d.curl, 1);
  assert.equal(d.brace, 0);
  assert.ok(Math.abs(d.pop - 0.502) < 0.001 && Math.abs(d.store - 0.2) < 0.001 && Math.abs(d.power - 0.8) < 0.001);
  assert.deepEqual([d.ball, d.curlKey, d.braceKey, d.pops], [true, true, false, 7]);
  assert.equal(decodeRangeActsExt(new Uint8Array(7)), null); // too short: no state
  assert.equal(decodeRangeActsExt(null), null);
});

test("no act: no light and no sound", () => {
  const fx = new ActFx();
  const seen = run(fx, null, 30);
  assert.deepEqual([fx.glow, fx.flash, fx.brace, seen.ready, seen.kick], [0, 0, 0, 0, 0]);
});

test("a ball glows from the moment that it can pop, with one tick sound for one press", () => {
  const fx = new ActFx();
  let seen = run(fx, acts({ curl: 0.3, curlKey: true }), 20);
  assert.equal(fx.glow, 0); // not deep enough: no pop yet, no light
  assert.equal(seen.ready, 0);
  seen = run(fx, acts({ curl: 0.9, curlKey: true, ball: true }), 30);
  assert.equal(seen.ready, 1); // one sound, at the change
  assert.ok(Math.abs(fx.glow - ACT_FX.glowReady) < 0.01);
  // The squash of a hit adds light
  run(fx, acts({ curl: 1, curlKey: true, ball: true, store: 1 }), 30);
  assert.ok(fx.glow > ACT_FX.glowReady + 0.9 * ACT_FX.glowSquash);
  // A pop, then he is a ready ball again with the key still down: no second tick sound
  run(fx, acts({ curl: 0.6, curlKey: true, pop: 1, pops: 1 }), 8);
  seen = run(fx, acts({ curl: 0.9, curlKey: true, ball: true, pops: 1 }), 20);
  assert.equal(seen.ready, 0);
  // The key goes up and down again: one new sound
  run(fx, acts({ curl: 0.2, pops: 1 }), 20);
  seen = run(fx, acts({ curl: 0.9, curlKey: true, ball: true, pops: 1 }), 20);
  assert.equal(seen.ready, 1);
});

test("a ball that meets no surface only goes dark, and a brace has no glow", () => {
  const fx = new ActFx();
  run(fx, acts({ curl: 1, curlKey: true, ball: true }), 20);
  let seen = run(fx, acts({ curl: 0.4 }), 40); // the key is up: no pop
  assert.equal(seen.kick, 0);
  assert.equal(fx.flash, 0);
  assert.equal(fx.glow, 0);
  seen = run(fx, acts({ brace: 1, braceKey: true }), 30);
  assert.deepEqual([fx.glow, seen.ready, fx.brace], [0, 0, 1]);
});

test("a pop: one flash and one kick sound, stronger with the energy that it gives back", () => {
  const weak = new ActFx();
  run(weak, acts({ curl: 1, curlKey: true, ball: true, pops: 3 }), 5);
  const w = run(weak, acts({ curl: 1, pop: 1, pops: 4, store: 0.1 }), 1);
  const strong = new ActFx();
  run(strong, acts({ curl: 1, curlKey: true, ball: true, pops: 3 }), 5);
  const s = run(strong, acts({ curl: 1, pop: 1, pops: 4, store: 0.9 }), 1);
  assert.ok(w.kick > 0 && s.kick > w.kick);
  assert.ok(strong.flash > weak.flash && weak.flash >= ACT_FX.flashMin);
  assert.equal(strong.glow, 0); // the flash takes the place of the glow
  // The flash is short, and the same count makes no second pop
  const after = run(strong, acts({ curl: 0.5, pops: 4 }), Math.ceil(ACT_FX.flashS / DT) + 2);
  assert.equal(after.kick, 0);
  assert.equal(strong.flash, 0);
});

test("the first state after a time with no state starts no pop, and a brace gives its level", () => {
  const fx = new ActFx();
  run(fx, acts({ pops: 200 }), 2);
  run(fx, null, 5);
  const seen = run(fx, acts({ brace: 0.8, braceKey: true, pops: 201 }), 3); // a pop that the page did not see
  assert.equal(seen.kick, 0);
  assert.ok(Math.abs(fx.brace - 0.8) < 1e-9);
  assert.equal(seen.ready, 0); // a brace does not pop: no ready sound
});

test("the Far Field: a held TENSE is a ready ball that glows, a popped touchdown flashes one time", () => {
  const fx = new ActFx();
  const mem = { pop: false, pops: 0 };
  const far = (tense, flags) => ({ tense, flags });
  assert.equal(farActs(null, FAR_FLAG, mem), null);
  assert.equal(farActs(far(0, FAR_FLAG.TOUCH), FAR_FLAG, mem), null); // no TENSE: no state
  let seen = run(fx, farActs(far(0.3, 0), FAR_FLAG, mem), 3); // the key just went down: not a ball yet
  assert.equal(seen.ready, 0);
  seen = run(fx, farActs(far(1, FAR_FLAG.ARMED), FAR_FLAG, mem), 12);
  assert.equal(seen.ready, 1);
  assert.ok(Math.abs(fx.glow - ACT_FX.glowReady) < 0.02 && fx.brace === 1);
  let kicks = 0;
  for (let i = 0; i < 12; i++) if (fx.step(farActs(far(0.6, FAR_FLAG.POP | FAR_FLAG.TOUCH), FAR_FLAG, mem), DT).kick > 0) kicks += 1;
  assert.equal(kicks, 1); // the flag stays for some frames: one pop
  assert.equal(mem.pops, 1);
  run(fx, farActs(far(0, 0), FAR_FLAG, mem), 30);
  assert.equal(fx.flash, 0);
  // The next pop of the chain
  run(fx, farActs(far(1, FAR_FLAG.ARMED), FAR_FLAG, mem), 4);
  seen = run(fx, farActs(far(1, FAR_FLAG.POP), FAR_FLAG, mem), 3);
  assert.ok(seen.kick > 0 && mem.pops === 2);
});
