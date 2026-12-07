// The Range's page logic (client/src/range_logic.js) with no WebGL: frames, camera, aim, card.
import test from "node:test";
import assert from "node:assert/strict";

import {
  CANNON,
  REST_DEG,
  cannonLift,
  cannonLowest,
  rangeLoopLevels,
  restAngleFor,
  DEBRIS,
  FOLLOW,
  FollowCamera,
  RANGE_SOUND,
  RangeContactGate,
  INTRO,
  LAUNCHER_BACK_M,
  LAUNCHER_FRAC,
  aimFromDrag,
  causeLine,
  debrisChunks,
  cardModel,
  followTarget,
  ghostKind,
  introAt,
  partCentroids,
  parseSurfPart,
  sparks,
  stageFrames,
  startsPerSecond,
  stepDamped,
  warmth,
  restHold,
} from "../../client/src/range_logic.js";

const S1 = {
  key: "s1",
  name: "Cardboard Door",
  size: [12, 5.5],
  launch: [0, 0],
  pieces: [
    { id: 1, key: "door", kind: "barrier", pos: [8, 3], angle: Math.PI / 2, length: 6, r: 0.12, goal: true },
    { id: 2, key: "foam", kind: "foam", pos: [12.6, 3], angle: Math.PI / 2, length: 6, r: 0.2, goal: false },
  ],
};
const S6 = { key: "s6", size: [36, 9], launch: [0, 4], pieces: [] };

const VIEW = [6.8, 3.825];
const TOP = 0.14; // the page's top band: 100 px of 720

test("the launcher view is 6.8 m wide at 16:9 with the launcher at its place and the floor at the bottom", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  assert.equal(f.launcher.w, 6.8);
  assert.ok(Math.abs(f.launcher.h - 3.825) < 1e-9);
  // Boop (0.39 m) stands about 74 px tall at 720p
  const px = (0.39 / f.launcher.h) * 720;
  assert.ok(px > 70 && px < 85, px);
  const left = f.launcher.cx - f.launcher.w / 2;
  const back = 3.2 - left;
  assert.ok(back >= LAUNCHER_FRAC * f.launcher.w - 1e-9 && back >= LAUNCHER_BACK_M - 1e-9);
  assert.ok(Math.abs(back - Math.max(LAUNCHER_FRAC * f.launcher.w, LAUNCHER_BACK_M)) < 1e-9);
  assert.ok(Math.abs(f.launcher.cy - f.launcher.h / 2 - -FOLLOW.floorMarginM) < 1e-9);
  assert.ok(Math.abs(f.launcher.topM - TOP * f.launcher.h) < 1e-9);
  // The overview holds the whole rig under the top band
  assert.ok(f.overview.cx - f.overview.w / 2 <= f.box.x0 && f.overview.cx + f.overview.w / 2 >= f.box.x1);
  assert.ok(f.overview.cy + f.overview.h / 2 - f.overview.topM >= f.box.y1 - 1e-9);
});

test("the cannon's breech shows: the launcher view keeps LAUNCHER_BACK_M on its left also on a narrow window", () => {
  const f = stageFrames(S6, 3.2, 0, VIEW, 4 / 3, TOP);
  assert.ok(3.2 - (f.launcher.cx - f.launcher.w / 2) >= LAUNCHER_BACK_M - 1e-9);
  // The breech is 0.66 m behind Boop (at -0.35 m) and 0.27 m round: all of it inside the left edge
  assert.ok(3.2 - 0.35 - 0.66 - 0.27 > f.launcher.cx - f.launcher.w / 2);
});

test("a high launch ledge lifts the launcher view so the launcher shows under the top band", () => {
  const f = stageFrames(S6, 3.2, 0, VIEW, 16 / 9, TOP);
  assert.ok(f.launcher.cy + f.launcher.h / 2 - f.launcher.topM >= 4 + 1.2 - 1e-9);
});

test("the follow is critically damped: no overshoot, and it settles", () => {
  let x = 0;
  let v = 0;
  let peak = 0;
  for (let i = 0; i < 600; i++) {
    [x, v] = stepDamped(x, v, 10, FOLLOW.omega, 1 / 60);
    peak = Math.max(peak, x);
  }
  assert.ok(peak <= 10 + 1e-9);
  assert.ok(Math.abs(x - 10) < 1e-3);
});

test("the camera keeps its size: a follow moves only the centre", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const cam = new FollowCamera();
  cam.cut(f.launcher);
  for (let i = 0; i < 120; i++) {
    const [tx, ty] = followTarget([3.2 + i * 0.1, 1 + Math.sin(i / 10)], f.launcher, f.box);
    cam.follow(tx, ty, 1 / 60);
    assert.equal(cam.w, f.launcher.w);
    assert.equal(cam.h, f.launcher.h);
  }
});

test("the follow target stays on the rig and never goes left of the launcher view", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const [x0] = followTarget([-50, 0], f.launcher, f.box);
  assert.equal(x0, f.launcher.cx);
  const [x1] = followTarget([f.box.x1 - 1, 0], f.launcher, f.box);
  assert.ok(x1 + f.launcher.w / 2 <= f.box.x1 + 0.5 + 1e-9);
  const [, yLow] = followTarget([8, 0.2], f.launcher, f.box);
  assert.equal(yLow, f.launcher.cy);
  const [, yHigh] = followTarget([8, 5.5], f.launcher, f.box);
  assert.ok(yHigh > yLow);
});

test("Boop comes first: over the rig's top or past its end he stays inside the view", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  for (const com of [
    [8, 30],
    [200, 1],
    [60, 25],
  ]) {
    const [cx, cy] = followTarget(com, f.launcher, f.box);
    assert.ok(com[0] <= cx + f.launcher.w / 2 - FOLLOW.keepM + 1e-9);
    assert.ok(com[1] <= cy + f.launcher.h / 2 - f.launcher.topM - FOLLOW.keepTopM + 1e-9);
  }
});

test("a fast lob stays on the screen: the hard limit after the damped step", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const cam = new FollowCamera();
  cam.cut(f.launcher);
  // 26 m/s at 82 deg, no drag: up about 34 m and down again
  const vx = 26 * Math.cos((82 * Math.PI) / 180);
  let vy = 26 * Math.sin((82 * Math.PI) / 180);
  let x = 3.2;
  let y = 0.3;
  for (let i = 0; i < 400 && y >= 0.2; i++) {
    const dt = 1 / 60;
    x += vx * dt;
    y += vy * dt;
    vy -= 9.81 * dt;
    const [tx, ty] = followTarget([x + 0.4 * vx, y + 0.4 * vy], f.launcher, f.box);
    cam.follow(tx, ty, dt);
    cam.keepInside(x, y, f.launcher.cy);
    assert.ok(Math.abs(x - cam.cx) <= cam.w / 2 - FOLLOW.insideM + 1e-9);
    // (the last step goes under the floor's level: the floor frame holds there)
    if (y > 0.1) assert.ok(y - cam.cy >= -(cam.h / 2 - FOLLOW.insideM) - 1e-9);
    assert.ok(y - cam.cy <= cam.h / 2 - cam.topM - FOLLOW.insideTopM + 1e-9); // under the top band
  }
});

test("a fast flat cannon shot: Boop stays inside the frame with room in front of him", () => {
  const S = { key: "s6", size: [60, 9], launch: [0, 0], pieces: [] };
  const f = stageFrames(S, 3.2, 0, VIEW, 16 / 9, TOP);
  for (const [v0, deg] of [
    [30, 8],
    [20, 30],
    [12, 45],
  ]) {
    const cam = new FollowCamera();
    cam.cut(f.launcher);
    const vx = v0 * Math.cos((deg * Math.PI) / 180);
    let vy = v0 * Math.sin((deg * Math.PI) / 180);
    let x = 3.2;
    let y = 0.6;
    const lead = [0, 0];
    let most = 0;
    for (let i = 0; i < 240 && y > 0.2; i++) {
      const dt = 1 / 60;
      x += vx * dt;
      y += vy * dt;
      vy -= 9.81 * dt;
      // The page's flow (client/src/range_mode.js): the smoothed lead, the damped follow, the hard limit
      const k = 1 - Math.exp(-dt / FOLLOW.leadTauS);
      lead[0] += (vx - lead[0]) * k;
      lead[1] += (vy - lead[1]) * k;
      const g = 2 / FOLLOW.omega;
      const [tx, ty] = followTarget([x + g * lead[0], y + g * lead[1]], f.launcher, f.box);
      cam.follow(tx, ty, dt);
      cam.keepInside(x, y, f.launcher.cy, vx);
      const fx = (x - (cam.cx - cam.w / 2)) / cam.w;
      most = Math.max(most, fx);
      assert.ok(fx >= FOLLOW.insideM / cam.w - 1e-9);
      // In front of him: at least FOLLOW.frontS of his flight (or the cap)
      const room = cam.cx + cam.w / 2 - x;
      assert.ok(room >= Math.min(FOLLOW.insideM + FOLLOW.frontS * vx, FOLLOW.frontMaxFrac * cam.w) - 1e-9, `${v0} ${room}`);
    }
    assert.ok(most < 0.7, `${v0} m/s: Boop at ${most} of the width`);
  }
});

test("a flat landing does not pull the view under its floor frame", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const cam = new FollowCamera();
  cam.cut(f.launcher);
  cam.keepInside(5, 0.03, f.launcher.cy); // Boop squashed flat: his centre 3 cm over the floor
  assert.equal(cam.cy, f.launcher.cy);
});

test("the intro: a still frame for 1.0 s, a 0.25 s fade, then done; a skip ends it", () => {
  assert.equal(introAt(0.5).phase, "still");
  const mid = introAt(INTRO.stillS + INTRO.fadeS / 2);
  assert.equal(mid.phase, "fade");
  assert.ok(Math.abs(mid.fade - 0.5) < 1e-9);
  assert.equal(introAt(INTRO.stillS + INTRO.fadeS + 0.01).phase, "done");
  assert.equal(introAt(0.2, true).phase, "done");
});

test("the aim goes against the drag, with the pull from its length", () => {
  const a = aimFromDrag(-1.0, -1.0, 2.0);
  assert.ok(Math.abs(a.angleDeg - 45) < 1e-9);
  assert.ok(Math.abs(a.pull - Math.SQRT2 / 2) < 1e-9);
  assert.ok(a.ok);
  assert.equal(aimFromDrag(-9, 0, 2).pull, 1);
  assert.equal(aimFromDrag(0, 9, 2, [-30, 85]).angleDeg, -30); // a drag up aims down, to the limit
  assert.equal(aimFromDrag(-0.05, 0, 2).ok, false); // a short pull cancels
});

test("warmth from 50 percent of the limit, sparks on gear from 75 percent", () => {
  assert.equal(warmth(0.4), 0);
  assert.equal(warmth(0.75), 0.5);
  assert.equal(warmth(1.2), 1);
  assert.equal(sparks(0.8, true), true);
  assert.equal(sparks(0.8, false), false);
  assert.equal(sparks(0.7, true), false);
});

test("the ghost's colour comes from the last result", () => {
  assert.equal(ghostKind("weak"), "soft");
  assert.equal(ghostKind("ko"), "hurt");
  assert.equal(ghostKind("pop"), "hurt");
  assert.equal(ghostKind("clear"), "clear");
});

test("the card's one line names the cause in plain words", () => {
  assert.match(causeLine({ result: "clear" }), /Cleared/);
  assert.equal(causeLine({ result: "ko", part: "pelvis", why: "crush_launch" }), "Too hard: his hips took the launcher's push and knocked him out. Pull less, or wear a chest pad.");
  assert.equal(causeLine({ result: "ko", part: "head", why: "crush" }), "Too hard: his head took the hit and knocked him out. Pull less, or wear a helmet.");
  assert.equal(causeLine({ result: "pop", part: "leg_l", why: "tear" }), "Too hard: his left leg stretched too far and popped off. Pull less, or wear kneepads.");
  assert.equal(causeLine({ result: "pop", part: "arm_r", why: "tear" }), "Too hard: his right arm stretched too far and popped off. Pull less.");
  // The advice follows the gear that the player owns: a better tier, or only "Pull less." at the top
  const hips = { result: "ko", part: "pelvis", why: "crush_launch" };
  const pad = (level) => [{ key: "chestpad", level, top: 2 }, { key: "helmet", level: 0, top: 2 }];
  assert.equal(causeLine(hips, pad(0)), "Too hard: his hips took the launcher's push and knocked him out. Pull less, or wear a chest pad.");
  assert.equal(causeLine(hips, pad(1)), "Too hard: his hips took the launcher's push and knocked him out. Pull less, or wear a better chest pad.");
  assert.equal(causeLine(hips, pad(2)), "Too hard: his hips took the launcher's push and knocked him out. Pull less.");
  // The sling's pouch holds his chest: its over-pull snaps the chest
  const chest = { result: "ko", part: "torso", why: "crush_launch", launcher: "sling" };
  assert.equal(causeLine(chest, pad(0)), "Too hard: the sling snapped his chest and knocked him out. Pull less, or wear a chest pad.");
  assert.equal(causeLine({ ...chest, launcher: "cannon" }, pad(0)), "Too hard: his chest took the launcher's push and knocked him out. Pull less, or wear a chest pad.");
  const soft = causeLine({ result: "weak", why: "soft", piece: "door", goals: [{ key: "door", force_n: 600, need_n: 1200, hits: 1, met: false }] });
  assert.equal(soft, "Too soft: the door took 50% of what it needs.");
  assert.match(causeLine({ result: "weak", why: "short", piece: "bell", goals: [{ key: "bell", hits: 0 }] }), /did not reach the bell/);
});

test("the card: two buys at most, the pay, and Next only after a clear or on an open stage", () => {
  const eco = {
    next: [
      { key: "helmet", name: "Helmet", tier: "Hard Hat", kind: "gear", now: "none", next: "x1.6", price: 30 },
      { key: "kneepads", name: "Kneepads", tier: "Foam Pads", kind: "gear", now: "none", next: "x1.6", price: 45 },
      { key: "sling", name: "Sling", tier: "Thick Band", kind: "launcher", now: "18 m/s", next: "22 m/s", price: 60 },
    ],
  };
  const clear = cardModel({ run: { result: "clear" }, eco, last: { total_cents: 5000 }, moneyCents: 5000, levelIdx: 0, levelsOpen: 1, levelCount: 6 });
  assert.equal(clear.buys.length, 2);
  assert.equal(clear.payCents, 5000);
  assert.equal(clear.next, true);
  assert.equal(clear.primary, "next");
  assert.deepEqual(clear.buys.map((b) => b.ok), [true, true]);
  const weak = cardModel({ run: { result: "weak", why: "short", goals: [] }, eco, last: { total_cents: 400 }, moneyCents: 400, levelIdx: 0, levelsOpen: 1, levelCount: 6 });
  assert.equal(weak.next, false);
  assert.equal(weak.primary, "again");
  assert.deepEqual(weak.buys.map((b) => b.ok), [false, false]);
  const last = cardModel({ run: { result: "clear" }, eco, last: {}, moneyCents: 0, levelIdx: 5, levelsOpen: 6, levelCount: 6 });
  // A tear: no kit answers it, the material does (once the swatches show)
  const tear = { result: "pop", part: "arm_l", why: "tear" };
  assert.ok(cardModel({ run: tear, eco, last: {}, moneyCents: 0, levelIdx: 5, levelsOpen: 6, levelCount: 6, materialsOpen: true }).line.endsWith("A firmer material holds together."));
  assert.ok(!cardModel({ run: tear, eco, last: {}, moneyCents: 0, levelIdx: 1, levelsOpen: 6, levelCount: 6 }).line.includes("material"));
  assert.equal(last.next, false);
  assert.match(last.line, /All six stages cleared/);
});

test("part centres from the surface positions", () => {
  const surf = parseSurfPart("0011");
  assert.deepEqual([...surf], [0, 0, 1, 1]);
  const pos = new Float32Array([0, 0, 0, 2, 0, 0, 0, 4, 0, 0, 6, 0]);
  const out = new Float64Array(7 * 3);
  const counts = partCentroids(pos, surf, 7, out);
  assert.equal(counts[0], 2);
  assert.deepEqual([out[0], out[1], out[2]], [1, 0, 0]);
  assert.deepEqual([out[3], out[4], out[5]], [0, 5, 0]);
});

test("a barrier break throws 18 to 24 chunks on with Boop", () => {
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (const [mat, len] of [["cardboard", 6], ["glass", 8], ["wood", 4], ["brick", 6.5]]) {
    const vel = [11, 3];
    const chunks = debrisChunks(mat, len, vel, 0.1, rnd);
    assert.ok(chunks.length >= DEBRIS.min && chunks.length <= DEBRIS.max, `${mat}: ${chunks.length} chunks`);
    // Every chunk flies on along Boop's way (forward), most of them fast
    const fwd = chunks.map((c) => (c.v[0] * 11 + c.v[1] * 3) / Math.hypot(11, 3));
    assert.ok(fwd.every((f) => f > 0), `${mat}: a chunk flies back`);
    const mean = fwd.reduce((a, b) => a + b, 0) / fwd.length;
    assert.ok(mean > 0.5 * Math.hypot(11, 3), `${mat}: chunks too slow (${mean.toFixed(2)} m/s)`);
    assert.ok(chunks.every((c) => c.t >= -0.5 && c.t <= 0.5 && c.size.every((v) => v > 0)));
    // Most start near where Boop went through
    const near = chunks.filter((c) => Math.abs(c.t - 0.1) * len < 0.3).length;
    assert.ok(near >= Math.round(DEBRIS.nearHit * chunks.length), `${mat}: ${near} near the hit`);
  }
  // A slow push still throws the chunks clear
  const slow = debrisChunks("brick", 6, [0.2, 0], 0, rnd);
  assert.ok(slow.every((c) => c.v[0] >= DEBRIS.minSpeed * DEBRIS.carry[0] * Math.cos(0.5) - 1e-9));
  // The pool holds four breaks
  assert.ok(DEBRIS.pool >= 4 * DEBRIS.max);
});

test("the Range's contact sounds: one landing thump, two fading bounces, then silence", () => {
  const g = new RangeContactGate();
  assert.equal(g.admit({ speed: 5 }, 0), false); // at the launcher
  g.setPhase("flight", 10);
  assert.equal(g.admit({ speed: 5 }, 10.1), false); // the launcher's own push
  assert.equal(g.admit({ speed: 1.0 }, 10.5), false); // too soft for a landing
  assert.equal(g.admit({ speed: 4 }, 10.6), 0); // the landing
  assert.equal(g.admit({ speed: 4 }, 10.7), false); // too soon
  assert.equal(g.admit({ speed: 2.0 }, 11.0), false); // a roll, not a bounce
  assert.equal(g.admit({ speed: 3 }, 11.0), RANGE_SOUND.bounceDb[1]);
  assert.equal(g.admit({ speed: 3 }, 11.4), RANGE_SOUND.bounceDb[2]);
  assert.equal(g.admit({ speed: 9 }, 12.0), false); // the run's three are gone
  g.setPhase("tally", 13);
  assert.equal(g.admit({ speed: 9 }, 13.5), false); // the card is up
  g.setPhase("room", 14);
  g.setPhase("flight", 15);
  assert.equal(g.admit({ speed: 3 }, 15.5), 0); // a new run
  assert.ok(RANGE_SOUND.bounceDb[1] < 0 && RANGE_SOUND.bounceDb[2] < RANGE_SOUND.bounceDb[1]);
  assert.ok(20 * Math.log10(RANGE_SOUND.airScale) <= -12 && 20 * Math.log10(RANGE_SOUND.airScale) >= -15);
});

test("starts per second: whole seconds and the busiest window", () => {
  const log = [0.1, 0.2, 0.3, 1.05, 1.1, 1.2, 1.25, 3.0].map((t) => ({ t: t + 100, kind: "x" }));
  const r = startsPerSecond(log, 100);
  assert.deepEqual(r.bins, [3, 4, 0, 1]);
  assert.equal(r.most, 5); // 0.3 .. 1.25
  assert.equal(r.total, 8);
});

test("the air and the stretch creak play in flight only on the Range, and as usual in the room", () => {
  for (const phase of ["room", "tally", "off", ""]) {
    assert.deepEqual(rangeLoopLevels(true, phase), { air: 0, stretch: 0 });
  }
  const f = rangeLoopLevels(true, "flight");
  assert.ok(f.air > 0 && f.air <= RANGE_SOUND.airScale && f.stretch > 0 && f.stretch <= 0.3);
  assert.deepEqual(rangeLoopLevels(false, "tally"), { air: 1, stretch: 1 });
});

test("each stage and each launcher starts at its own rest angle, then keeps its own last aim", () => {
  const rests = {};
  assert.equal(restAngleFor(rests, 1, "sling"), REST_DEG.sling);
  rests["1|sling"] = 70; // stage 2's high lob
  assert.equal(restAngleFor(rests, 2, "cannon"), REST_DEG.cannon); // stage 3's cannon does not take it
  assert.equal(restAngleFor(rests, 2, "sling"), REST_DEG.sling);
  assert.equal(restAngleFor(rests, 1, "sling"), 70);
});

test("the Spring Cannon's breech stays over the floor at every aim angle", () => {
  for (let deg = -30; deg <= 85; deg += 0.5) {
    const low = CANNON.pivotY + cannonLift(deg) + cannonLowest(deg);
    assert.ok(low >= CANNON.marginM - 1e-9, `${deg} deg: ${low}`);
  }
  // The breech end itself (0.66 m behind Boop) at 70 deg, the angle that sank it
  const a = (70 * Math.PI) / 180;
  const breechLow = CANNON.pivotY + cannonLift(70) - CANNON.backM * Math.sin(a) - CANNON.radiusM * Math.cos(a);
  assert.ok(breechLow >= CANNON.marginM - 1e-9);
  // At its rest the lift stays small: a short post
  assert.ok(cannonLift(REST_DEG.cannon) < 0.35);
});

test("the bell's clear says the bell", () => {
  const bell = causeLine({ result: "clear", goals: [{ key: "bell", kind: "target", met: true }] });
  assert.ok(bell.includes("rang the bell"));
  const wall = causeLine({ result: "clear", goals: [{ key: "door", kind: "barrier", met: true }] });
  assert.ok(wall.includes("broke through"));
});

test("in the tally the camera target holds still for a rock and moves for a roll", () => {
  let held = restHold(null, 9.28, 1.56);
  assert.deepEqual(held, [9.28, 1.56]);
  // A rock of a few millimetres each way: the held target does not move
  for (const dx of [0.001, -0.0006, -0.0002, 0.0025, 0.007, -0.004]) {
    held = restHold(held, 9.28 + dx, 1.56 + 0.5 * dx);
    assert.deepEqual(held, [9.28, 1.56]);
  }
  // A real roll of 0.3 m: the target follows to the edge of the dead zone, one way only
  let last = held[0];
  for (let i = 1; i <= 30; i += 1) {
    held = restHold(held, 9.28 + 0.01 * i, 1.56);
    assert.ok(held[0] >= last);
    last = held[0];
  }
  assert.ok(Math.abs(held[0] - (9.58 - FOLLOW.restDeadM)) < 1e-9);
});
