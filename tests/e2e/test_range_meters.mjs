// The Range's meters (client/src/range_meters.js) with no DOM: each mark and each fill is a number of
// the server (SCENE.range.meters, last_run.meters: server/range_meters.py). The runs are real:
// tests/e2e/fixtures/hurt_readout_runs.json (tests/server/record_hurt_readout.py).
// tests/server/test_range_meters.py checks the server's numbers against the game's own.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

import { METERS, createMeters, fmtForce, forceAt, hitBar, hitTone, scaleMax, speedBar, speedForForce, speedTone } from "../../client/src/range_meters.js";

const DATA = JSON.parse(fs.readFileSync(new URL("./fixtures/hurt_readout_runs.json", import.meta.url), "utf8"));
const RUNS = Object.fromEntries(DATA.runs.map((r) => [r.name, r]));
const meters = (name) => RUNS[name].run.meters;

test("each run of the fixture has the meters: marks, top speed and hardest hit", () => {
  for (const r of DATA.runs) {
    const m = r.run.meters;
    assert.ok(m && m.marks, r.name);
    assert.ok(Array.isArray(m.marks.v) && m.marks.v.length === m.marks.force_n.length, r.name);
    assert.ok(Math.abs(m.top_speed_mps - r.run.measures.top_speed_mps) < 0.006, r.name);
  }
});

test("the page's table is the server's: force at a speed, and the speed of a goal's need", () => {
  for (const r of DATA.runs) {
    const mk = r.run.meters.marks;
    mk.v.forEach((v, i) => assert.ok(Math.abs(forceAt(v, mk) - mk.force_n[i]) < 0.5, `${r.name} row ${i}`));
    if (mk.need_n > 0) assert.ok(Math.abs(speedForForce(mk.need_n, mk) - mk.break_mps) < 0.01, `${r.name} ${mk.goal}`);
  }
});

test("the speed bar: the green mark at the goal's break speed, the red one at his hurt speed", () => {
  const mk = meters("ko_wall").marks;
  const max = scaleMax(mk, 25);
  assert.equal(max % METERS.scaleRound, 0);
  assert.ok(max >= mk.hurt_mps && max >= mk.break_mps && max >= 25);
  const bar = speedBar(mk.hurt_mps + 1, mk, max);
  assert.equal(bar.marks.find((m) => m.kind === "break").at, mk.break_mps / max);
  assert.equal(bar.marks.find((m) => m.kind === "hurt").at, mk.hurt_mps / max);
  assert.equal(bar.tone, "hurt");
  assert.equal(speedTone(mk.break_mps + 0.1, mk), "break");
  assert.equal(speedTone(mk.break_mps - 0.1, mk), "calm");
  assert.equal(bar.text, `${Math.round(mk.hurt_mps + 1)} m/s`);
});

test("the hit bar: a green mark at the same place as on the speed bar", () => {
  for (const r of DATA.runs) {
    const m = r.run.meters;
    if (!(m.marks.need_n > 0)) continue;
    const max = scaleMax(m.marks, 30);
    const sp = speedBar(0, m.marks, max).marks.find((x) => x.kind === "break");
    const hb = hitBar(null, m.marks, max).marks.find((x) => x.kind === "break");
    assert.ok(Math.abs(sp.at - hb.at) < 1e-3, r.name);
    // With no hit, the red mark is the force of a wall hit at his hurt speed: the speed bar's red mark
    const sr = speedBar(0, m.marks, max).marks.find((x) => x.kind === "hurt");
    const hr = hitBar(null, m.marks, max).marks.find((x) => x.kind === "hurt");
    assert.ok(Math.abs(sr.at - hr.at) < 1e-3, r.name);
  }
});

test("the hit bar's fill passes the red mark exactly when the hit hurt him, and the green one when it broke the goal", () => {
  let hurt = 0;
  let broke = 0;
  for (const r of DATA.runs) {
    const h = r.run.meters.hit;
    if (!h) continue;
    const max = 200; // no clamp: the order of fill and marks is the order of the forces
    const b = hitBar(h, r.run.meters.marks, max);
    assert.equal(b.force, h.force_n);
    const red = b.marks.find((x) => x.kind === "hurt");
    if (red) assert.equal(b.fill >= red.at - 1e-9, h.share >= 1, `${r.name} red`);
    const green = b.marks.find((x) => x.kind === "break");
    if (h.need_n > 0) {
      assert.equal(b.fill >= green.at - 1e-9, h.force_n >= h.need_n, `${r.name} green`);
      // A break needs the force (a hit with the force breaks nothing when he was out before it)
      if (h.broke) assert.ok(b.fill >= green.at - 1e-9, `${r.name} broke`);
    }
    // The colour by where the fill stands: red past the red mark, green past the green mark, else plain
    const tone = red && b.fill >= red.at - 1e-9 ? "hurt" : green && b.fill >= green.at - 1e-9 ? "break" : "calm";
    assert.equal(b.tone, tone, r.name);
    assert.equal(hitTone(h), h.share >= 1 ? "hurt" : h.need_n > 0 && h.force_n >= h.need_n ? "break" : "calm", r.name);
    if (h.share >= 1) hurt++;
    if (h.broke) broke++;
  }
  assert.ok(hurt >= 2, "the fixture has hits that hurt him");
  assert.ok(broke >= 2, "the fixture has hits that broke the goal");
});

test("the card's hit is the hit that decided the run: a hurt, else the goal hit, not a harder landing", () => {
  assert.equal(meters("clear").hit.key, "door");
  assert.equal(meters("clear").hit.broke, true);
  assert.equal(meters("soft").hit.key, "door");
  assert.ok(meters("soft").hit.force_n < meters("soft").hit.need_n);
});

test("the KO and the torn arm: the run's hit is the one on the bricks, past his mark", () => {
  const ko = meters("ko_wall").hit;
  assert.equal(ko.key, "bricks");
  assert.equal(ko.part, "head");
  assert.ok(ko.force_n >= ko.lim_n && ko.force_n >= ko.need_n && ko.broke);
  const arm = meters("torn_arm").hit;
  assert.equal(arm.key, "bricks");
  assert.equal(arm.part, RUNS.torn_arm.run.part);
  assert.ok(arm.share >= 1 && arm.force_n >= arm.lim_n);
});

test("a hit fades: a whole level fills the force, a half level half of it", () => {
  const m = meters("ko_wall");
  const max = scaleMax(m.marks, 25);
  const full = hitBar(m.hit, m.marks, max, 1);
  const half = hitBar(m.hit, m.marks, max, 0.5);
  assert.ok(Math.abs(half.fill - full.fill / 2) < 1e-9);
  assert.deepEqual(half.marks, full.marks);
});

test("the force's text: newtons, then kilonewtons", () => {
  assert.equal(fmtForce(850.4), "850 N");
  assert.equal(fmtForce(3234.8), "3.2 kN");
  assert.equal(fmtForce(-3), "0 N");
});

/** A small stand-in for the page's document: createMeters needs elements, style and a head. */
function fakeDoc() {
  const mk = (tag) => {
    const e = {
      tag,
      style: {},
      className: "",
      hidden: false,
      children: [],
      textContent: "",
      firstChild: null,
      append(...xs) {
        this.children.push(...xs);
      },
      appendChild(x) {
        this.children.push(x);
        return x;
      },
      after() {},
    };
    Object.defineProperty(e, "innerHTML", {
      set(v) {
        e.firstChild = mk("svg");
        e._html = v;
      },
      get() {
        return e._html || "";
      },
    });
    return e;
  };
  return { createElement: mk, head: mk("head") };
}

test("the band: a softer hit during the hold of a harder one does not take its place, and a hit fades", () => {
  const m = createMeters(fakeDoc());
  const marks = meters("ko_wall").marks;
  const wall = { n: 41, force_n: 3234.8, need_n: 3000, broke: true, share: 1.22, lim_n: 2801.2, kind: "piece", key: "bricks", part: "head" };
  const floor = { n: 42, force_n: 1160.3, need_n: 0, broke: false, share: 0.2, lim_n: 3551.8, kind: "floor", key: "", part: "arm_r" };
  const base = { phase: "flight", aiming: false, speed: 20, launcherTop: 25, marks, runHit: null, top: 0 };
  m.update({ ...base, hit: wall }, 1000);
  assert.equal(m.state().n, 41);
  assert.equal(m.state().hit.tone, "hurt");
  // The landing 0.4 s later: the wall hit stays
  m.update({ ...base, hit: floor }, 1400);
  assert.equal(m.state().n, 41);
  // After the hold and the fade, the bar is empty; the skipped landing does not come back
  m.update({ ...base, hit: floor }, 1000 + 1000 * (METERS.holdS + METERS.fadeS) + 50);
  assert.equal(m.state().n, -1);
  assert.equal(m.state().hit.fill, 0);
  // A harder hit takes the place of a softer one at once
  m.update({ ...base, hit: { ...floor, n: 43 } }, 5000);
  m.update({ ...base, hit: { ...wall, n: 44 } }, 5100);
  assert.equal(m.state().n, 44);
  // After the run: the run's hit; in the room: no hit
  m.update({ ...base, phase: "tally", hit: null, runHit: wall, top: 23.4 }, 6000);
  assert.equal(m.state().n, 41);
  assert.equal(m.state().speed.text, "23 m/s");
  m.update({ ...base, phase: "room", hit: null }, 7000);
  assert.equal(m.state().n, -1);
});

test("the marks' pictures: the goal's picture on the green mark, Boop knocked out on the red one, side by side when the marks are close", async () => {
  const { goalIcon, HURT_ICON, tagShift } = await import("../../client/src/range_meters.js");
  for (const key of ["door", "glass", "bricks", "shutter", "timber", "bell", "drum", "other"]) assert.match(goalIcon(key), /^<svg[\s\S]*<\/svg>$/);
  assert.notEqual(goalIcon("bricks"), goalIcon("glass"));
  assert.match(HURT_ICON, /<svg/);
  // Far apart: no shift; close: pushed apart so both pictures stay whole (22 px each)
  assert.deepEqual(tagShift(0.2, 0.8, 320), { break: 0, hurt: 0 });
  const sh = tagShift(0.5, 0.51, 320);
  assert.ok(sh.break < 0 && sh.hurt > 0);
  assert.ok(Math.abs((0.51 - 0.5) * 320 + sh.hurt - sh.break) >= 24 - 1e-9);
  // The speed bar's green mark names the stage's goal; the hit bar's the goal that he hit
  const mk = meters("ko_wall").marks;
  assert.equal(speedBar(10, mk, 30).marks.find((x) => x.kind === "break").goal, "bricks");
  assert.equal(hitBar(meters("clear").hit, meters("clear").marks, 25).marks.find((x) => x.kind === "break").goal, "door");
});

test("the band: no green mark on a stage with no goal (the Far Field)", () => {
  const mk = { ...meters("ko_wall").marks, goal: "", need_n: 0, break_mps: null };
  const bar = speedBar(10, mk, scaleMax(mk, 25));
  assert.deepEqual(bar.marks.map((x) => x.kind), ["hurt"]);
  assert.deepEqual(hitBar(null, mk, 30).marks.map((x) => x.kind), ["hurt"]);
});
