// The Range's goals page (client/src/range_goals.js): the plain logic. Run: node --test tests/e2e/test_range_goals.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { GOALS_UI, crewArt, crewModel, goalAt, goalValue, goalsModel, medalArt, newCrew, newMedals } from "../../client/src/range_goals.js";
import { payWord } from "../../client/src/range_logic.js";
import { glyph } from "../../client/src/range_look/ui_icons.js";

// The goals as the server sends them (server/range_goals.py GoalState.payload)
const MEDALS = ["bronze", "silver", "gold", "platinum"];
function track(key, name, unit, ats, { best = 0, medals = 0, count = false, streak = false, now = 0, next = null } = {}) {
  return {
    key, name, unit, text: `${name} text`, count, streak, now, best, medals,
    tiers: ats.map((at, i) => ({ tier: i + 1, medal: MEDALS[i], at, dollars: [8, 30, 90, 250][i], got: i < medals })),
    next,
  };
}
function goals() {
  return {
    tracks: [
      track("distance", "Distance", "m", [25, 150, 450, 1000], {
        best: 138, medals: 1, next: { medal: "silver", at: 150, more: 12, share: 0.904, text: "12 m more for the silver distance medal" },
      }),
      track("force", "Top force", "N", [1500, 3500, 7000, 12000], {
        best: 0, medals: 0, next: { medal: "bronze", at: 1500, more: 1500, share: 0, text: "1,500 N more for the bronze force medal" },
      }),
      track("air", "Airtime", "s", [2, 10, 40, 90], { best: 95.5, medals: 4, next: null }),
      track("landing", "Clean landing", "", [1, 5, 15, 40], {
        best: 4, medals: 1, count: true, streak: true, now: 2,
        next: { medal: "silver", at: 5, more: 3, share: 0.4, text: "3 more clean landings in a row for the silver landing medal" },
      }),
    ],
    nearest: { track: "distance", medal: "silver", at: 150, more: 12, share: 0.904, text: "12 m more for the silver distance medal" },
    medals: 6,
    medals_max: 16,
  };
}

test("the goals model: each track with its medals as got, next and later", () => {
  const m = goalsModel(goals());
  assert.deepEqual(m.tracks.map((t) => t.key), ["distance", "force", "air", "landing"]);
  const [dist, force, air, landing] = m.tracks;
  assert.deepEqual(dist.tiers.map((t) => t.state), ["got", "next", "later", "later"]);
  assert.deepEqual(force.tiers.map((t) => t.state), ["next", "later", "later", "later"]);
  assert.deepEqual(air.tiers.map((t) => t.state), ["got", "got", "got", "got"]);
  // One step to take for each track at most
  for (const t of m.tracks) assert.ok(t.tiers.filter((x) => x.state === "next").length <= 1, t.key);
  assert.equal(dist.tiers[1].name, "Silver distance medal");
  assert.equal(dist.top, "bronze");
  assert.equal(force.top, "");
  assert.equal(air.top, "platinum");
  assert.equal(m.medals, 6);
  assert.equal(m.max, 16);
});

test("the goals model: the best and the next medal in plain words", () => {
  const m = goalsModel(goals());
  const [dist, force, air, landing] = m.tracks;
  assert.equal(dist.bestText, "138 m");
  assert.equal(dist.line, "12 m more for the silver distance medal.");
  assert.ok(Math.abs(dist.share - 0.904) < 1e-9);
  assert.equal(force.bestText, GOALS_UI.words.none);
  assert.equal(air.bestText, "96 s");
  assert.equal(air.line, GOALS_UI.words.top);
  assert.equal(air.share, 1);
  assert.equal(landing.bestText, "4 in a row");
  assert.equal(landing.streak, true);
  assert.equal(landing.now, 2, "the row that he has now (a hurt run ends it)");
  assert.equal(landing.line, "3 more clean landings in a row for the silver landing medal.");
  assert.equal(dist.streak, false);
  // The card's one line: the nearest next medal
  assert.deepEqual(m.nearest, { track: "distance", medal: "silver", text: "12 m more for the silver distance medal." });
  // No goals yet (an old server, or before the first scene): an empty page and no line, no throw
  const none = goalsModel(null);
  assert.deepEqual(none.tracks, []);
  assert.equal(none.nearest, null);
  assert.equal(goalsModel({ tracks: [], nearest: null }).max, 0);
});

test("a track's values in plain words", () => {
  const dist = { unit: "m" };
  const air = { unit: "s" };
  const land = { unit: "", count: true, streak: true };
  assert.equal(goalValue(dist, 1234.4), "1,234 m");
  assert.equal(goalValue(air, 2.46), "2.5 s");
  assert.equal(goalValue(air, 38.4), "38 s");
  assert.equal(goalValue({ unit: "N" }, 3499.6), "3,500 N");
  assert.equal(goalValue(land, 1), "1 in a row");
  assert.equal(goalValue(land, 12), "12 in a row");
  assert.equal(goalValue({ unit: "", count: true }, 12), "12");
  assert.equal(goalAt(dist, 1000), "1,000 m");
  assert.equal(goalAt(land, 5), "5");
});

test("the new medals of a run come from its pay lines", () => {
  const pay = {
    lines: [
      { kind: "test", key: "s1", text: "Door", cents: 600, value: 0.5 },
      { kind: "medal", key: "distance", text: "Bronze distance medal", cents: 800, value: 1 },
      { kind: "medal", key: "air", text: "Silver airtime medal", cents: 3000, value: 2 },
    ],
  };
  assert.deepEqual(newMedals(pay), [
    { track: "distance", tier: 1, text: "Bronze distance medal", cents: 800 },
    { track: "air", tier: 2, text: "Silver airtime medal", cents: 3000 },
  ]);
  assert.deepEqual(newMedals(null), []);
  assert.deepEqual(newMedals({ lines: [{ kind: "clear", cents: 100 }] }), []);
});

test("each medal has a picture in its metal", () => {
  const seen = new Set();
  for (const medal of MEDALS) {
    for (const key of ["distance", "far", "force", "air", "landing"]) {
      const art = medalArt(medal, key);
      assert.ok(art.startsWith("<svg") && art.endsWith("</svg>"), `${medal} ${key}`);
      assert.ok(!art.includes("undefined") && !art.includes("NaN"), `${medal} ${key}`);
      assert.ok(art.includes(GOALS_UI.metals[medal][0]), `${medal}: its metal`);
      seen.add(art);
    }
  }
  assert.equal(seen.size, 20, "each medal of each track has its own picture");
});

test("the side log names a medal, and the bar has a medal mark of its own", () => {
  const pay = { lines: [{ kind: "test", key: "s1", text: "Door: test pay", cents: 600, value: 0.5 }, { kind: "medal", key: "force", text: "Bronze top force medal", cents: 400, value: 1 }] };
  const [m] = newMedals(pay);
  assert.equal(payWord({ kind: "medal", text: m.text }), "bronze top force medal");
  assert.equal(payWord(pay.lines.find((x) => x.kind !== "medal")), "50% force", "the run's own line keeps its word");
  // The Goals control's mark is not the fallback mark
  assert.notEqual(glyph("medal"), glyph("no-such-mark"));
  assert.ok(medalArt("gold", "force").includes("<circle"));
});

// The Band Crew as the server sends it (server/range_goals.py GoalState.crew)
const crew = (over = {}) => ({
  odo_m: 38200,
  level: 0,
  top: 3,
  next_m: 40000,
  more_m: 1800,
  share: 0.955,
  levels: [
    { level: 1, at_m: 40000, text: "Band Crew 1: one", got: false },
    { level: 2, at_m: 120000, text: "Band Crew 2: two", got: false },
    { level: 3, at_m: 250000, text: "Band Crew 3: three", got: false },
  ],
  ...over,
});

test("the Band Crew: the odometer, the next step and the levels", () => {
  assert.equal(goalsModel(goals()).crew, null); // a server with no crew: no row
  assert.equal(crewModel(null), null);
  const m = goalsModel({ ...goals(), crew: crew() }).crew;
  assert.equal(m.level, 0);
  assert.equal(m.top, 3);
  assert.equal(m.odoText, "38.2 km");
  assert.equal(m.share, 0.955);
  assert.equal(m.line, "1.80 km more for Band Crew 1.");
  assert.deepEqual(m.levels.map((x) => [x.level, x.atText, x.state]), [[1, "40.0 km", "next"], [2, "120 km", "later"], [3, "250 km", "later"]]);
  const two = crewModel(crew({ odo_m: 150000, level: 2, more_m: 150000, share: 0.1667 }));
  assert.deepEqual(two.levels.map((x) => x.state), ["got", "got", "next"]);
  assert.equal(two.line, "150 km more for Band Crew 3.");
  const top = crewModel(crew({ odo_m: 512345, level: 3, next_m: null, more_m: 0, share: 1 }));
  assert.equal(top.share, 1);
  assert.equal(top.line, GOALS_UI.crew.top);
  assert.deepEqual(top.levels.map((x) => x.state), ["got", "got", "got"]);
});

test("a run's new crew levels come from its pay lines, with no money", () => {
  const pay = { lines: [{ kind: "test", cents: 500 }, { kind: "crew", key: "crew", text: "Band Crew 2: two", cents: 0, value: 2 }, { kind: "medal", key: "far", value: 1, cents: 2000 }] };
  assert.deepEqual(newCrew(pay), [{ level: 2, text: "Band Crew 2: two" }]);
  assert.deepEqual(newCrew(null), []);
  assert.equal(newMedals(pay).some((x) => x.track === "crew"), false);
  for (let lv = 0; lv <= 4; lv += 1) assert.ok(crewArt(lv).startsWith("<svg") && crewArt(lv).includes(GOALS_UI.crew.colors[lv]));
});

test("the card folds many new medals into one row: the Viaduct's seven keep Again and Next on the page (ship-3, 2026-12-09)", async () => {
  const { MEDALS_FOLD, cardMedalsModel } = await import("../../client/src/range_goals.js");
  const seven = Array.from({ length: 7 }, (_, i) => ({ track: `t${i}`, tier: 1 + (i % 3), text: `Medal ${i}`, cents: 300 + 100 * i }));
  const f = cardMedalsModel(seven, []);
  assert.equal(f.fold, true);
  assert.equal(f.count, 7);
  assert.equal(f.cents, seven.reduce((n, x) => n + x.cents, 0));
  // One or two medals keep a row each; the crew's new level counts too
  assert.equal(cardMedalsModel(seven.slice(0, 2), []).fold, false);
  assert.equal(cardMedalsModel(seven.slice(0, MEDALS_FOLD - 1), [{ level: 2, text: "Crew 2" }]).fold, true);
  assert.equal(cardMedalsModel([], []).count, 0);
});
