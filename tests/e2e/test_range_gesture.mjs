// The Range's one-finger flight controls (client/src/range_gesture.js): a tap never reads as a tuck.
import test from "node:test";
import assert from "node:assert/strict";
import { FlightGesture, TAP_MAX_MS } from "../../client/src/range_gesture.js";

test("a tap is a puff and never changes the pose", () => {
  const g = new FlightGesture();
  const acts = [...g.press(1, 0, true), ...g.tick(100), ...g.release(1, 180, true)];
  assert.deepEqual(acts, ["puff"]);
  assert.equal(g.spread, false);
});

test("a hold spreads after the tap time and letting go tucks", () => {
  const g = new FlightGesture();
  assert.deepEqual(g.press(1, 0, true), []);
  assert.deepEqual(g.tick(TAP_MAX_MS - 1), []);
  assert.deepEqual(g.tick(TAP_MAX_MS), ["spread"]);
  assert.deepEqual(g.release(1, 900, true), ["tuck"]);
});

test("a tap with a second finger during a hold puffs and keeps the spread", () => {
  const g = new FlightGesture();
  g.press(1, 0, true);
  assert.deepEqual(g.tick(400), ["spread"]);
  assert.deepEqual(g.press(2, 500, true), []);
  assert.deepEqual(g.release(2, 600, true), ["puff"]);
  assert.equal(g.spread, true);
  assert.deepEqual(g.release(1, 1200, true), ["tuck"]);
});

test("before the puff opens a press spreads at once and a tap is no puff", () => {
  const g = new FlightGesture();
  assert.deepEqual(g.press(1, 0, false), ["spread"]);
  assert.deepEqual(g.release(1, 100, false), ["tuck"]);
});

test("a long press is never a puff", () => {
  const g = new FlightGesture();
  g.press(1, 0, true);
  g.tick(300);
  assert.deepEqual(g.release(1, 320, true), ["tuck"]);
});

test("a release with no tick after a long press is no puff either", () => {
  const g = new FlightGesture();
  g.press("key", 0, true);
  assert.deepEqual(g.release("key", TAP_MAX_MS + 50, true), []);
  assert.equal(g.spread, false);
});
