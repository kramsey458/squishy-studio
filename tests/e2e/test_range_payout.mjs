// The Range's payout as motion (client/src/range_payout.js): the plain logic. Run: node --test tests/e2e/test_range_payout.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { PAYOUT, PLACES, flyMs, pagePoint, payoutMotes, payoutPlan, payoutPoints, placeOf } from "../../client/src/range_payout.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const group = (plan, place) => plan.groups.find((g) => g.place === place);

test("each pay line leaves the place that earned it", () => {
  assert.equal(placeOf({ kind: "first" }), "goal");
  assert.equal(placeOf({ kind: "clear" }), "goal");
  assert.equal(placeOf({ kind: "test" }), "goal");
  assert.equal(placeOf({ kind: "distance" }), "landing");
  assert.equal(placeOf({ kind: "air" }), "apex");
  assert.equal(placeOf({ kind: "medal", key: "distance" }), "landing");
  assert.equal(placeOf({ kind: "medal", key: "force" }), "hit");
  assert.equal(placeOf({ kind: "medal", key: "air" }), "apex");
  assert.equal(placeOf({ kind: "medal", key: "landing" }), "landing");
  // A kind that the page does not know leaves Boop
  assert.equal(placeOf({ kind: "new" }), "landing");
  assert.equal(placeOf(null), "landing");
});

test("a larger pay sends more motes, to a limit", () => {
  assert.equal(payoutMotes(0, 100), 0);
  assert.equal(payoutMotes(40, 100), PAYOUT.base);
  assert.equal(payoutMotes(60, 100), PAYOUT.base + 2);
  assert.equal(payoutMotes(100, 100), PAYOUT.base + 2);
  assert.equal(payoutMotes(200, 100), PAYOUT.base + 4);
  assert.equal(payoutMotes(400, 100), PAYOUT.base + 6);
  assert.equal(payoutMotes(1e9, 100), PAYOUT.motes);
  // The first pay has no usual pay yet
  assert.equal(payoutMotes(500, 0), PAYOUT.base + 2);
  // A first clear is a large moment, also when its prize is small
  assert.equal(payoutMotes(40, 100, 1, true), PAYOUT.firstClear);
  assert.equal(payoutMotes(1e9, 100, 1, true), PAYOUT.motes);
  // Never fewer motes than places
  assert.equal(payoutMotes(10, 1000, PAYOUT.base + 1), PAYOUT.base + 1);
});

test("a clear of a stage: the prize leaves the goal and the medals leave their places", () => {
  const lines = [
    { kind: "first", key: "s1", cents: 5000 },
    { kind: "medal", key: "force", cents: 300 },
    { kind: "medal", key: "landing", cents: 300 },
  ];
  const plan = payoutPlan(lines, 0);
  assert.equal(plan.total, 5600);
  assert.equal(plan.count, PAYOUT.firstClear);
  assert.deepEqual(plan.groups.map((g) => g.place), ["hit", "goal", "landing"]);
  assert.equal(plan.count, sum(plan.groups.map((g) => g.motes.length)));
  // The cents of the motes add to the pay exactly
  for (const g of plan.groups) assert.equal(sum(g.motes.map((m) => m.cents)), g.cents);
  assert.equal(sum(plan.groups.flatMap((g) => g.motes.map((m) => m.cents))), 5600);
  // The prize is the large share: more motes and larger motes
  const goal = group(plan, "goal");
  const hit = group(plan, "hit");
  assert.ok(goal.motes.length > hit.motes.length);
  assert.ok(goal.size > hit.size);
  assert.equal(hit.motes.length, 1);
  assert.deepEqual(goal.kinds, ["first"]);
});

test("a Field flight: the distance pay leaves the landing place and the airtime pay leaves the top", () => {
  const plan = payoutPlan(
    [
      { kind: "distance", key: "field", cents: 9000, value: 300 },
      { kind: "air", key: "field", cents: 3000, value: 30 },
      { kind: "medal", key: "air", cents: 2000 },
    ],
    6000
  );
  assert.deepEqual(plan.groups.map((g) => g.place), ["apex", "landing"]);
  const apex = group(plan, "apex");
  const landing = group(plan, "landing");
  assert.equal(apex.cents, 5000);
  assert.deepEqual(apex.kinds, ["air", "medal"]);
  assert.equal(landing.cents, 9000);
  assert.ok(landing.motes.length > apex.motes.length);
  assert.ok(landing.size > apex.size);
  assert.ok(Math.abs(apex.share + landing.share - 1) < 1e-9);
  assert.equal(plan.count, payoutMotes(14000, 6000, 2));
});

test("the sizes and the times stay in their limits", () => {
  const one = payoutPlan([{ kind: "clear", cents: 100 }], 100);
  assert.equal(one.groups[0].size, PAYOUT.sizeMax);
  const big = payoutPlan(
    [
      { kind: "distance", cents: 5e6 },
      { kind: "air", cents: 5e6 },
      { kind: "medal", key: "force", cents: 100 },
      { kind: "clear", cents: 100 },
    ],
    100
  );
  assert.equal(big.count, PAYOUT.motes);
  assert.deepEqual(big.groups.map((g) => g.place), PLACES);
  let lastDelay = -1;
  for (const g of big.groups) {
    assert.ok(g.motes.length >= 1);
    assert.ok(g.size >= PAYOUT.sizeMin && g.size <= PAYOUT.sizeMax);
    for (const m of g.motes) {
      assert.ok(m.cents > 0);
      assert.ok(m.delayMs >= 0 && m.delayMs <= PAYOUT.spreadMs);
      lastDelay = Math.max(lastDelay, m.delayMs);
    }
  }
  assert.ok(lastDelay > 0);
  // The whole motion is short: the last mote lands inside 1.7 s
  assert.ok(PAYOUT.spreadMs + PAYOUT.flyMsMax <= 1700);
  assert.equal(flyMs(0), PAYOUT.flyMs);
  assert.equal(flyMs(1e6), PAYOUT.flyMsMax);
});

test("no pay gives no plan", () => {
  assert.deepEqual(payoutPlan([], 100), { total: 0, count: 0, groups: [] });
  assert.deepEqual(payoutPlan(null, 100), { total: 0, count: 0, groups: [] });
  assert.deepEqual(payoutPlan([{ kind: "test", cents: 0 }], 100), { total: 0, count: 0, groups: [] });
});

test("a place off the page sends its motes from the edge of the page", () => {
  assert.deepEqual(pagePoint({ x: 500, y: 400 }, 1920, 1080), { x: 500, y: 400, off: false });
  // The top of a long flight: far up and behind
  assert.deepEqual(pagePoint({ x: -4000, y: -900 }, 1920, 1080), { x: PAYOUT.edge, y: PAYOUT.top + PAYOUT.edge, off: true });
  assert.deepEqual(pagePoint({ x: 5000, y: 3000 }, 1920, 1080), { x: 1920 - PAYOUT.edge, y: 1080 - PAYOUT.edge, off: true });
  // Under the bar counts as off the page
  assert.equal(pagePoint({ x: 500, y: 10 }, 1920, 1080).off, true);
  assert.equal(pagePoint({ x: NaN, y: 10 }, 1920, 1080), null);
  assert.equal(pagePoint(null, 1920, 1080), null);
});

test("a place that the run does not have uses the nearest place that it has", () => {
  const landing = { x: 900, y: 700 };
  const all = payoutPoints({ apex: { x: 300, y: 200 }, hit: { x: 800, y: 500 }, goal: { x: 820, y: 480 }, landing }, 1920, 1080);
  assert.deepEqual(all.apex, { x: 300, y: 200, off: false });
  assert.deepEqual(all.goal, { x: 820, y: 480, off: false });
  assert.deepEqual(all.hit, { x: 800, y: 500, off: false });
  const noGoal = payoutPoints({ hit: { x: 800, y: 500 }, landing }, 1920, 1080);
  assert.deepEqual(noGoal.goal, noGoal.hit);
  const noHit = payoutPoints({ goal: { x: 820, y: 480 }, landing }, 1920, 1080);
  assert.deepEqual(noHit.hit, noHit.goal);
  const only = payoutPoints({ landing }, 1920, 1080);
  assert.deepEqual(only.apex, { x: 900, y: 700, off: false });
  assert.deepEqual(only.goal, only.landing);
  assert.deepEqual(only.hit, only.landing);
  // No point at all: the middle of the page
  assert.deepEqual(payoutPoints({}, 1000, 800).landing, { x: 500, y: 400, off: false });
});
