// The run card's read-out (client/src/hurt_readout.js, hurt_readout_view.js) with no DOM: each fact on
// the panel is a number of the run's record. The runs are real: tests/e2e/fixtures/hurt_readout_runs.json
// (tests/server/record_hurt_readout.py). tests/server/test_range_readout.py checks the record against
// the run's own numbers.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

import {
  BAND_WORDS,
  PARTS,
  READOUT,
  coverOf,
  isHurtBand,
  missLabel,
  missOf,
  partBand,
  pct,
  pieceSeg,
  readoutModel,
  surfaceOf,
} from "../../client/src/hurt_readout.js";
import { figureSvg, stripSvg, surfaceSvg } from "../../client/src/hurt_readout_view.js";

const DATA = JSON.parse(fs.readFileSync(new URL("./fixtures/hurt_readout_runs.json", import.meta.url), "utf8"));
const RUNS = Object.fromEntries(DATA.runs.map((r) => [r.name, r]));
const modelOf = (name) => readoutModel(RUNS[name].run, RUNS[name].level, null);

test("the fixture holds the four cases of the card", () => {
  for (const k of ["ko_launch", "ko_wall", "torn_arm", "torn_legs", "short", "soft", "over", "clear"]) assert.ok(RUNS[k], k);
});

test("each part's band on the figure is its record: its state, or its share against the bands", () => {
  for (const r of DATA.runs) {
    const m = readoutModel(r.run, r.level, null);
    if (!m.figure) continue;
    for (const p of PARTS) {
      const rec = r.run.hurt.parts[p];
      const band = m.figure.parts[p].band;
      if (rec.state) assert.equal(band, rec.state, `${r.name} ${p}`);
      else if (rec.share >= READOUT.nearFrom) assert.equal(band, "near", `${r.name} ${p}`);
      else if (rec.share >= READOUT.bruisedFrom) assert.equal(band, "bruised", `${r.name} ${p}`);
      else assert.equal(band, "fine", `${r.name} ${p}`);
      assert.equal(m.figure.parts[p].share, rec.share);
    }
  }
});

test("each row is a hit of the record: its part, share, percent, speed and state", () => {
  for (const r of DATA.runs) {
    const m = readoutModel(r.run, r.level, null);
    const hits = r.run.hurt.hits;
    for (const row of m.rows) {
      const own = hits.filter((x) => row.parts.includes(x.part));
      assert.equal(own.length, row.parts.length, `${r.name}: each part of a row is a hit`);
      const top = Math.max(...own.map((x) => x.share));
      assert.equal(row.share, top);
      assert.equal(row.pct, `${Math.round(100 * top)}%`);
      assert.equal(row.speed, Math.round(Math.max(...own.map((x) => x.speed_mps))));
      for (const x of own) assert.equal(partBand(x), row.band, `${r.name} ${x.part}`);
      // The bar: the share over 150 %, and the limit's mark at 2/3
      assert.equal(row.bar.fill, Math.min(1, top / READOUT.barMax));
      assert.ok(Math.abs(row.bar.limit - 2 / 3) < 1e-9);
      assert.equal(row.bar.over, top > 1);
      // A row is a part that gave out, or one that came near its limit
      assert.ok(isHurtBand(row.band) || row.share >= READOUT.rowsFrom, `${r.name} ${row.word}`);
    }
    assert.ok(m.rows.length <= READOUT.rowsMax);
  }
});

test("a hurt run: the part that gave out leads, with the run's own share", () => {
  for (const name of ["ko_launch", "ko_wall", "torn_arm", "torn_legs"]) {
    const { run } = RUNS[name];
    const m = modelOf(name);
    assert.equal(m.mode, "hurt");
    assert.ok(m.rows[0].parts.includes(run.part), name);
    assert.equal(m.rows[0].share >= run.part_share - 1e-9, true, name);
    assert.equal(m.rows[0].band, run.result === "ko" ? "ko" : run.why.startsWith("tear") ? "torn" : "broken");
    assert.equal(m.figure.badges[run.part], 1);
    assert.equal(m.wide, true);
  }
});

test("the knock-out at the launch: the sling's push, at the launch's speed, and no chest pad", () => {
  const { run } = RUNS.ko_launch;
  const m = modelOf("ko_launch");
  const r0 = m.rows[0];
  assert.equal(r0.word, "Chest");
  assert.equal(r0.bandWord, BAND_WORDS.ko);
  assert.equal(r0.surface.kind, "launcher");
  assert.equal(r0.surface.word, "the sling's push");
  assert.equal(r0.speed, Math.round(run.launch.speed_mps));
  assert.equal(r0.pct, pct(run.part_share));
  assert.equal(r0.cover.word, "No chest pad");
  // The head had the helmet of the kit: the figure wears it
  assert.equal(m.figure.parts.head.cover.word, "Hard Hat");
  // The strip marks the hurt at the launcher
  assert.deepEqual(m.strip.marks[0].at, [RUNS.ko_launch.level.launch[0], RUNS.ko_launch.level.launch[1] + 0.4]);
});

test("the knock-out at the wall: the bricks, met from the left, at the record's speed", () => {
  const { run } = RUNS.ko_wall;
  const hit = run.hurt.hits[0];
  const m = modelOf("ko_wall");
  const r0 = m.rows[0];
  assert.equal(r0.word, "Head");
  assert.equal(r0.surface.word, "the bricks");
  assert.equal(r0.surface.mat, "brick");
  assert.equal(r0.speed, Math.round(hit.speed_mps));
  assert.ok(r0.n[0] === hit.n[0] && r0.n[1] === hit.n[1], `${r0.n} ${hit.n}`); // the values (-0 is 0)
  assert.deepEqual(m.strip.marks[0].at, hit.at);
  assert.equal(r0.cover.word, "Hard Hat");
  assert.ok(Math.abs(r0.cover.factor - run.hurt.cover.head.factor) < 1e-9);
});

test("a torn arm: torn off, nothing on the arms, and the pose that he held", () => {
  const m = modelOf("torn_arm");
  const r0 = m.rows[0];
  assert.equal(r0.word, "Left arm");
  assert.equal(r0.band, "torn");
  assert.equal(r0.cover.word, "Nothing on the arms");
  assert.equal(r0.pose, "spread");
  assert.equal(r0.surface.word, "the bricks");
});

test("both legs torn at the launch: one row for the pair, with the cannon's push", () => {
  const { run } = RUNS.torn_legs;
  const m = modelOf("torn_legs");
  const r0 = m.rows[0];
  assert.deepEqual([...r0.parts].sort(), ["leg_l", "leg_r"]);
  assert.equal(r0.word, "Both legs");
  assert.equal(r0.surface.word, "the cannon's push");
  assert.equal(r0.cover.word, "No kneepads");
  const top = Math.max(...run.hurt.hits.filter((x) => x.part.startsWith("leg")).map((x) => x.share));
  assert.equal(r0.share, top);
  assert.equal(m.figure.badges.leg_l, 1);
  assert.equal(m.figure.badges.leg_r, 1);
});

test("a miss that stops short: the gap from his farthest point to the goal's face", () => {
  const { run, level } = RUNS.short;
  const m = modelOf("short");
  assert.equal(m.mode, "miss");
  assert.equal(m.figure, null); // no part came near its limit: no figure
  assert.equal(m.rows.length, 0);
  const door = level.pieces.find((p) => p.key === "door");
  const [x0, , x1, , r] = pieceSeg(door);
  const gap = Math.min(x0, x1) - r - run.hurt.front_x;
  assert.ok(gap > 0.3, `gap ${gap}`);
  assert.equal(m.strip.miss.kind, "short");
  assert.ok(Math.abs(m.strip.miss.gapM - gap) < 1e-9);
  assert.equal(missLabel(m.strip.miss), `${gap.toFixed(1)} m short`);
  // The strip shows his path and his stop, as the record has them
  assert.deepEqual(m.strip.path, run.hurt.path);
  assert.deepEqual(m.strip.stop, run.hurt.stop);
  assert.ok(stripSvg(m.strip, 304).includes(`${gap.toFixed(1)} m short`));
});

test("a soft miss: the share of the goal's need that he gave", () => {
  const { run } = RUNS.soft;
  const g = run.goals.find((x) => x.key === run.piece);
  const m = modelOf("soft");
  assert.equal(m.strip.miss.kind, "soft");
  assert.equal(missLabel(m.strip.miss), `${Math.round((100 * g.force_n) / g.need_n)}% of the force`);
});

test("a high miss: he hit the wall over the goal", () => {
  const m = modelOf("over");
  assert.equal(RUNS.over.run.passed, "high");
  assert.equal(m.strip.miss.kind, "high");
  assert.equal(missLabel(m.strip.miss), "hit above it");
  // His loads stayed under the near band: no rows, no figure
  assert.equal(m.rows.length, 0);
});

test("a clean clear shows nothing, or only the figure when a part came near its limit", () => {
  const { run } = RUNS.clear;
  const m = modelOf("clear");
  const top = Math.max(...PARTS.map((p) => run.hurt.parts[p].share));
  if (top < READOUT.clearFigureFrom) {
    assert.equal(m.mode, "");
    assert.equal(m.figure, null);
  } else {
    assert.equal(m.mode, "close");
  }
  assert.equal(m.rows.length, 0);
  // A clear with a part near its limit: the figure only
  const close = JSON.parse(JSON.stringify(run));
  close.hurt.parts.head.share = 0.8;
  const mc = readoutModel(close, RUNS.clear.level, null);
  assert.equal(mc.mode, "close");
  assert.equal(mc.figure.parts.head.band, "near");
  assert.equal(mc.rows.length, 0);
});

test("the panel gives facts, no advice", () => {
  const advice = /\b(should|try|buy|wear|pull less|aim|shop|next time|use)\b/i;
  for (const r of DATA.runs) {
    const m = readoutModel(r.run, r.level, null);
    for (const row of m.rows) {
      for (const s of [row.word, row.bandWord, row.surface.word, row.cover.word]) assert.ok(!advice.test(s), `${r.name}: ${s}`);
    }
    if (m.strip?.miss?.kind) assert.ok(!advice.test(missLabel(m.strip.miss)));
  }
});

test("the words of surfaces and covers", () => {
  assert.equal(surfaceOf({ kind: "floor" }).word, "the floor");
  assert.equal(surfaceOf({ kind: "floor", band: "pond" }).word, "the pond");
  assert.equal(surfaceOf({ kind: "piece", key: "door", goal: true, mat: "cardboard" }).word, "the door");
  assert.equal(surfaceOf({ kind: "piece", key: "lintel", mat: "concrete" }).word, "the wall over the door");
  assert.equal(surfaceOf({ kind: "piece", key: "toy_2", toy: "mattress" }).word, "the mattress");
  assert.equal(surfaceOf({ kind: "launcher", key: "cannon" }).word, "the cannon's push");
  assert.equal(surfaceOf({ kind: "stretch" }).word, "a stretch in the air");
  assert.equal(surfaceOf(null).word, "a hit");
  assert.equal(coverOf({ head: { row: "helmet", tier: 2, name: "Crash Helmet", factor: 2.4 } }, "head").word, "Crash Helmet");
  assert.equal(coverOf({ head: { row: "helmet", tier: 0, name: "", factor: 1 } }, "head").word, "No helmet");
  assert.equal(coverOf({ arm_l: null }, "arm_l").word, "Nothing on the arms");
});

test("the pictures: numbered badges on the figure, and a picture for each kind of surface", () => {
  const m = modelOf("ko_wall");
  const svg = figureSvg(m.figure);
  for (const [p, n] of Object.entries(m.figure.badges)) assert.ok(svg.includes(`data-part="${p}"`) && svg.includes(`>${n}</text>`), p);
  for (const kind of ["floor", "ceiling", "wall", "side", "piece", "debris", "launcher", "stretch", "unknown"]) {
    const s = surfaceSvg({ kind, mat: "brick" }, [-1, 0]);
    assert.ok(s.startsWith("<svg") && s.endsWith("</svg>"), kind);
    assert.ok(!/NaN|undefined/.test(s), kind);
  }
  for (const r of DATA.runs) {
    const mm = readoutModel(r.run, r.level, null);
    if (mm.figure) assert.ok(!/NaN|undefined/.test(figureSvg(mm.figure)), r.name);
    if (mm.strip) assert.ok(!/NaN|undefined/.test(stripSvg(mm.strip, 364)), r.name);
  }
});

test("no strip on an endless course, and nothing for a run with no record", () => {
  const { run, level } = RUNS.ko_wall;
  assert.equal(readoutModel(run, { ...level, endless: true }, null).strip, null);
  assert.equal(readoutModel({ ...run, hurt: undefined }, level, null).mode, "");
  assert.equal(readoutModel(null).mode, "");
});

test("a miss: its kind from the run's why and passed", () => {
  assert.equal(missOf({ result: "weak", why: "over", passed: "under", goals: [] }, null).kind, "under");
  assert.equal(missOf({ result: "weak", why: "over", passed: "over", goals: [] }, null).kind, "over");
  assert.equal(missOf({ result: "ko", why: "crush" }, null).kind, "");
});

// ---------------------------------------------------------------------------
// Ship-3 faults (2026-12-09): a failed try with no hurt always says what happened, as a fact
// ---------------------------------------------------------------------------

test("each failed try with no hurt has a row of facts: one plain line and its bar on one scale", async () => {
  const { missFacts } = await import("../../client/src/hurt_readout.js");
  const advice = /\b(should|try|buy|wear|pull less|aim|shop|next time|use|more|harder)\b/i;
  for (const name of ["short", "soft", "over"]) {
    const m = modelOf(name);
    assert.equal(m.mode, "miss", name);
    assert.ok(m.miss && m.miss.line, `${name}: the row of facts`);
    assert.ok(!advice.test(m.miss.line), `${name}: ${m.miss.line}`);
    assert.deepEqual(m.miss, missFacts(RUNS[name].run, RUNS[name].level), name);
  }
  // A clear and a hurt run have no row of a miss
  for (const name of ["clear", "ko_wall", "torn_arm"]) assert.equal(modelOf(name).miss, null, name);
});

test("a short miss: how far short of the goal, and how far he came against where the goal stands", () => {
  const { run, level } = RUNS.short;
  const m = modelOf("short");
  const door = level.pieces.find((p) => p.key === "door");
  const [x0, , x1, , r] = pieceSeg(door);
  const near = Math.min(x0, x1) - r;
  const gap = near - run.hurt.front_x;
  assert.equal(m.miss.kind, "short");
  assert.equal(m.miss.goal, "door");
  assert.match(m.miss.line, new RegExp(`^Stopped ${gap.toFixed(1)} m short of the door`));
  assert.equal(m.miss.bar.unit, "distance");
  assert.equal(m.miss.bar.mark, 1);
  const lx = Number(level.launch[0]) || 0;
  assert.ok(Math.abs(m.miss.bar.fill - (run.hurt.front_x - lx) / (near - lx)) < 1e-9);
  assert.equal(m.miss.bar.need, `the door at ${(near - lx).toFixed(1)} m`);
  // A hit on a wall that is not the goal: the line names it ("stopped where")
  const walled = JSON.parse(JSON.stringify(run));
  walled.meters.hit = { ...walled.meters.hit, kind: "piece", key: "wall", need_n: 0 };
  const mw = readoutModel(walled, level, null);
  assert.equal(mw.miss.line, `Stopped ${gap.toFixed(1)} m short of the door, after a hit on the wall.`);
});

test("a soft miss: his hit against the goal's need, on one scale, in newtons", () => {
  const { run } = RUNS.soft;
  const g = run.goals.find((x) => x.key === run.piece);
  const m = modelOf("soft");
  assert.equal(m.miss.kind, "soft");
  const kn = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)} kN` : `${Math.round(n)} N`);
  assert.equal(m.miss.line, `Hit the door with ${kn(g.force_n)}. It needs ${kn(g.need_n)}.`);
  assert.equal(m.miss.bar.unit, "force");
  const top = Math.max(g.need_n, g.force_n);
  assert.ok(Math.abs(m.miss.bar.fill - g.force_n / top) < 1e-9);
  assert.ok(Math.abs(m.miss.bar.mark - g.need_n / top) < 1e-9);
  assert.ok(m.miss.bar.fill < m.miss.bar.mark);
  assert.equal(m.miss.bar.value, kn(g.force_n));
  assert.equal(m.miss.bar.need, `needs ${kn(g.need_n)}`);
});

test("a miss over the goal: where he stopped past it; a hit above it: the wall over it", () => {
  const m = modelOf("over");
  assert.equal(m.miss.kind, "high");
  assert.equal(m.miss.line, "Hit the wall above the door.");
  // Over: the goal's mark on the distance bar, his stop past it
  const { run, level } = RUNS.short;
  const door = level.pieces.find((p) => p.key === "door");
  const [x0, , x1, , r] = pieceSeg(door);
  const far = Math.max(x0, x1) + r;
  const over = { ...JSON.parse(JSON.stringify(run)), why: "over", passed: "over" };
  over.hurt.stop = [far + 4.12, 0.3];
  const mo = readoutModel(over, level, null);
  assert.equal(mo.miss.kind, "over");
  assert.equal(mo.miss.line, "Flew over the door and stopped 4.1 m past it.");
  assert.equal(mo.miss.bar.fill, 1);
  assert.ok(mo.miss.bar.mark > 0 && mo.miss.bar.mark < 1);
  const under = { ...over, passed: "under" };
  assert.match(readoutModel(under, level, null).miss.line, /^Went under the door/);
});
