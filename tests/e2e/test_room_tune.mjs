// The player's size and strength in the play room, and an aim line that is the path of the
// prop (docs/worklog/room-tune.md). The owner (2026-12-07): "i want some ability to
// scale/control the size and magnitude of forces for like fans ... also aiming in a 3d space
// is hard sometimes and it misses boop when i would expect a collision".
import test from "node:test";
import assert from "node:assert/strict";

import {
  PRESS_LAG_MS,
  boopOffset,
  clampAimToRoom,
  clampPropSize,
  dialToPropSize,
  fanAirOnProp,
  flightPieces,
  isPropTool,
  parsePropSizes,
  pickWithLag,
  pressLagShifts,
  propSizeLimits,
  propSizeToDial,
  propSpec,
  solveAimVelocity,
  stepPropSize,
  sweptHitsPiece,
  traceBallisticHitOnBoop,
} from "../../client/src/controls_logic.js";
import {
  FALLBACK_KINDS,
  HANDLE,
  buildSaveFromScene,
  dragHandle,
  handleAt,
  handlePoints,
  parseSave,
  pieceRadius,
  sizeFromGrip,
  sizeGripPoint,
  tuneLimits,
} from "../../client/src/room_build_logic.js";

const G = [0, -9.81, 0];

// A fan (size 2, power 3) and two props, flown by the server (tests/server: the CPU stand-in,
// 2026-12-07): the prop's centre after 10, 20 and 30 ticks (50 substeps each).
const SERVER = {
  pieces: [{ id: 1, kind: "fan", pos: [-1.5, 0.1], angle: 0.15, length: 0.24, on: true, size: 2.0, power: 3.0 }],
  kinds: {
    plank: { r: 0.025, lo: 0.12, hi: 4.0, d: 0.6 },
    peg: { r: 0.035, lo: 0.0, hi: 0.0, d: 0.0 },
    spikes: { r: 0.045, lo: 0.12, hi: 3.0, d: 0.5 },
    pad: { r: 0.035, lo: 0.15, hi: 2.0, d: 0.4 },
    fan: { r: 0.07, lo: 0.24, hi: 0.24, d: 0.24 },
  },
  fan: { reach: 2.6, mouth_w: 0.16, spread: 0.12, force_prop: 24.0, centre_k: 22.0, lat_damp: 3.0 },
  min: [-4.8, 0.0, -0.8],
  max: [4.8, 2.6, 0.8],
  flights: [
    {
      mass: 0.85,
      radius: 0.065,
      start: [-3.0, 1.0, 0.10000000149011612],
      vel: [5.0, 2.0, -0.30000001192092896],
      path: [
        [-2.202953, 1.198968, 0.051866],
        [-1.739539, 1.751004, 0.007213],
        // The fan blows it to the ceiling before tick 30 and it comes back down: the line ends there.
        null,
      ],
    },
    {
      mass: 60.0,
      radius: 0.19,
      start: [-3.200000047683716, 0.6000000238418579, 0.0],
      vel: [4.0, 3.0, 0.0],
      path: [
        [-2.55822, 0.945908, 0.0],
        [-1.963411, 1.005743, 0.0],
        [-1.421194, 0.813485, 0.0],
      ],
    },
  ],
};

const dist3 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

/** A ball of points (Boop as a stand-in): n points on a sphere of radius rad at c. */
function pointBall(c, rad, n = 400) {
  const out = new Float32Array(n * 3);
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (2 * (i + 0.5)) / n;
    const rr = Math.sqrt(1 - y * y);
    const th = golden * i;
    out[i * 3] = c[0] + rad * rr * Math.cos(th);
    out[i * 3 + 1] = c[1] + rad * y;
    out[i * 3 + 2] = c[2] + rad * rr * Math.sin(th);
  }
  return out;
}

// ---------------------------------------------------------------------------
// The aim line is the path of the prop
// ---------------------------------------------------------------------------

test("aim line: a prop flies through a sized, strong fan on the server's path", () => {
  const pieces = flightPieces(SERVER.pieces, SERVER.kinds, SERVER.fan);
  for (const f of SERVER.flights) {
    f.path.forEach((want, i) => {
      const n = 50 * (i + 1);
      const tr = traceBallisticHitOnBoop({
        startPos: f.start,
        vel: f.vel,
        gravity: G,
        roomMin: SERVER.min,
        roomMax: SERVER.max,
        propRadius: f.radius,
        propMass: f.mass,
        maxTime: (n - 0.5) / 300,
        pieces,
      });
      if (want === null) {
        assert.ok(tr.hitWall && tr.hitPoint[1] > SERVER.max[1] - f.radius - 1e-6, "the line stops at the ceiling");
        return;
      }
      assert.ok(!tr.hitWall && !tr.hitPiece && !tr.hitBoop, "a free flight");
      const got = tr.points[tr.points.length - 1];
      assert.ok(dist3(got, want) < 2e-4, `flight ${f.mass} kg, ${n} substeps: ${got} vs ${want}`);
    });
  }
});

test("aim line: no fan, no drag of the line of before: a long throw lands where the server's does", () => {
  // With drag 0.9985 per substep a 30 m/s throw loses ~36 % of its speed in 1 s and flies
  // ~20 % less far: the line of before (no drag) drew it about 6 m past where it goes.
  const tr = traceBallisticHitOnBoop({ startPos: [-9, 10, 0], vel: [30, 4, 0], gravity: G, roomMin: [-10, 0, -1], roomMax: [30, 30, 1], maxTime: 0.9999 });
  let x = -9;
  let vx = 30;
  for (let i = 0; i < 300; i++) {
    vx *= 0.9985;
    x += vx / 300;
  }
  assert.ok(Math.abs(tr.points[tr.points.length - 1][0] - x) < 1e-6, `${tr.points[tr.points.length - 1][0]} vs ${x}`);
  assert.ok(x < -9 + 30 * 0.85, "drag shortens the throw");
});

test("aim line: a prop at 400 m/s does not jump over Boop or a thin plank", () => {
  const surf = pointBall([0, 0.2, 0], 0.15);
  const tr = traceBallisticHitOnBoop({
    startPos: [-9, 0.2, 0],
    vel: [400, 0, 0],
    gravity: [0, 0, 0],
    roomMin: [-10, 0, -1],
    roomMax: [10, 5, 1],
    propRadius: 0.065,
    surfPos: surf,
    nVerts: 400,
  });
  assert.ok(tr.hitBoop, "the 1.3 m substeps still touch Boop");
  assert.ok(tr.hitPoint[0] < -0.1, `the touch is on his near side: ${tr.hitPoint[0]}`);
  const plank = flightPieces([{ id: 7, kind: "plank", pos: [2, 1], angle: Math.PI / 2, length: 2 }], FALLBACK_KINDS);
  assert.ok(sweptHitsPiece(plank[0], 1.0, 1.0, 3.3, 1.0, 0.065) > 0, "a move of 2.3 m across a 5 cm plank hits it");
  const tp = traceBallisticHitOnBoop({ startPos: [-9, 1, 0], vel: [400, 0, 0], gravity: [0, 0, 0], roomMin: [-10, 0, -1], roomMax: [10, 5, 1], pieces: plank });
  assert.ok(tp.hitPiece && tp.pieceId === 7 && Math.abs(tp.hitPoint[0] - (2 - 0.025 - 0.08)) < 0.02);
});

test("aim line: a moving Boop is hit where he will be, not where he was drawn", () => {
  const surf = pointBall([0, 1, 0], 0.15);
  const base = { startPos: [-2, 1, 0], vel: [10, 0, 0], gravity: [0, 0, 0], roomMin: [-3, 0, -2], roomMax: [3, 3, 2], propRadius: 0.065, surfPos: surf, nVerts: 400 };
  assert.ok(traceBallisticHitOnBoop(base).hitBoop, "a still Boop is hit");
  const away = traceBallisticHitOnBoop({ ...base, boopVel: [0, 0, 2] });
  assert.ok(!away.hitBoop, "he moves 0.4 m out of the line in the flight: no hit");
  const lead = traceBallisticHitOnBoop({ ...base, vel: [10, 0, 2], boopVel: [0, 0, 2] });
  assert.ok(lead.hitBoop, "a throw that leads him hits him");
});

test("boopOffset: velocity, gravity in the air, the lead of the drawn Boop and the floor", () => {
  assert.deepEqual(boopOffset(null, 1), [0, 0, 0]);
  const o = boopOffset({ vel: [1, 0, 0], lead: 0.05 }, 0.2);
  assert.ok(Math.abs(o[0] - 0.25) < 1e-12);
  const f = boopOffset({ vel: [0, 0, 0], acc: [0, -9.81, 0], floorGap: 0.3 }, 1);
  assert.equal(f[1], -0.3, "he stops on the floor");
});

test("aim at a foot on the floor: the line touches the foot, not the floor in front of it", () => {
  // A foot: a small ball on the floor. The aimed point is low on its front, lower than the
  // ball's radius, so the centre of the ball can never get there.
  const foot = pointBall([0, 0.04, 0], 0.04);
  const room = { roomMin: [-2, 0, -2], roomMax: [2, 2, 2] };
  const aim = [0, 0.02, 0.04];
  const start = [0, 0.6, 1.5];
  const r = 0.065;
  const fly = (target) => {
    const { vel, t } = solveAimVelocity({ startPos: start, aim: target, speed: 8, gravity: G });
    return traceBallisticHitOnBoop({ startPos: start, vel, gravity: G, ...room, propRadius: r, surfPos: foot, nVerts: 400, maxTime: t + 0.2 });
  };
  const raw = fly(aim);
  assert.ok(!raw.hitBoop && raw.hitWall, "aimed with its centre at the point, the ball meets the floor first");
  const held = clampAimToRoom(aim, room.roomMin, room.roomMax, r);
  assert.ok(Math.abs(held[1] - (r + 0.005)) < 1e-12 && held[0] === 0 && held[2] === 0.04);
  assert.ok(fly(held).hitBoop, "aimed a radius above the floor, the ball touches the foot");
  assert.deepEqual(clampAimToRoom([0.5, 1, -0.3], room.roomMin, room.roomMax, r), [0.5, 1, -0.3], "a point well in the room stays");
  assert.ok(Math.abs(clampAimToRoom([2.5, 1, 0], room.roomMin, room.roomMax, r)[0] - (2 - r - 0.005)) < 1e-12, "a wall too");
});

test("press on a moving Boop: a press where he was a moment before picks him", () => {
  // Boop moves 0.625 px/ms to the right on the screen. Now (t = 100 ms) his centre is at x 162.5.
  const trail = [];
  for (let t = 0; t <= 96; t += 16) trail.push({ tMs: t, x: 100 + 0.625 * t, y: 100 });
  const now = [162.5, 100];
  const disk = (x, y) => ({ vertex: 7, distPx: Math.max(0, Math.hypot(x - now[0], y - now[1]) - 30) });
  const shifts = pressLagShifts(trail, 100, now);
  assert.ok(shifts.length === trail.length && shifts[0].lagMs === 4, "newest first");
  // A press at x 110: on Boop as he was drawn 36 ms before (x 140), 22.5 px behind him now
  const p = pickWithLag(disk, 110, 100, 0, shifts);
  assert.equal(p.vertex, 7);
  assert.equal(p.distPx, 0);
  assert.equal(p.lagMs, 36, "the newest place of Boop that the press is on");
  assert.equal(pickWithLag(disk, 162.5, 100, 0, shifts).lagMs, 0, "a press on him as he is now has no lag");
  // A press where he never was in the time: no pick on him
  const far = pickWithLag(disk, 40, 100, 0, shifts);
  assert.ok(far.distPx > 0 && far.lagMs === 0);
  // Older places than PRESS_LAG_MS do not count
  const old = [{ tMs: 100 - PRESS_LAG_MS - 20, x: 0, y: 100 }];
  assert.equal(pressLagShifts(old, 100, now).length, 0);
  // A still Boop: no shifts, so a press beside him is not a press on him
  const still = trail.map((e) => ({ ...e, x: 162.5 }));
  assert.equal(pressLagShifts(still, 100, now).length, 0);
  assert.equal(pickWithLag(disk, 110, 100, 0, pressLagShifts(still, 100, now)).distPx, 22.5);
});

test("solveAimVelocity: the solved throw passes through the aim with drag and a fan, at the asked speed", () => {
  const pieces = flightPieces(SERVER.pieces, SERVER.kinds, SERVER.fan);
  for (const [aim, speed, mass] of [
    [[-1.4, 1.2, 0.1], 12, 0.85],
    [[0.5, 1.8, -0.2], 25, 0.85],
    [[-1.6, 0.9, 0.0], 8, 60.0],
  ]) {
    const start = [-3.5, 1.0, 0.0];
    const { vel, t } = solveAimVelocity({ startPos: start, aim, speed, gravity: G, propMass: mass, pieces });
    const tr = traceBallisticHitOnBoop({ startPos: start, vel, gravity: G, roomMin: SERVER.min, roomMax: SERVER.max, propRadius: 0.001, propMass: mass, maxTime: t + 0.1, pieces, pointsMax: 100000 });
    let best = Infinity;
    for (const p of tr.points) best = Math.min(best, dist3(p, aim));
    assert.ok(best < 0.03, `aim ${aim}: nearest ${best.toFixed(4)} m`);
    const sp = Math.hypot(...vel);
    assert.ok(Math.abs(sp - speed) / speed < 0.12, `speed ${sp.toFixed(2)} for ${speed}`);
  }
});

test("fanAirOnProp: no push outside the jet, and a larger fan reaches farther and wider", () => {
  const p1 = flightPieces([{ kind: "fan", pos: [0, 0.1], angle: 0, length: 0.24, size: 1 }], FALLBACK_KINDS)[0];
  const p3 = flightPieces([{ kind: "fan", pos: [0, 0.1], angle: 0, length: 0.24, size: 3 }], FALLBACK_KINDS)[0];
  assert.equal(fanAirOnProp(p1, 0, 3.5, 0, 0, 1, 1 / 300), null, "past the reach of a size 1 fan");
  assert.ok(fanAirOnProp(p3, 0, 3.5, 0, 0, 1, 1 / 300)[1] > 0, "a size 3 fan reaches 7.8 m");
  assert.equal(fanAirOnProp(p1, 0.9, 0.6, 0, 0, 1, 1 / 300), null, "beside a size 1 jet");
  assert.ok(fanAirOnProp(p3, 0.9, 0.6, 0, 0, 1, 1 / 300)[1] > 0, "inside a size 3 jet");
  const strong = flightPieces([{ kind: "fan", pos: [0, 0.1], angle: 0, length: 0.24, power: 10 }], FALLBACK_KINDS)[0];
  const a = fanAirOnProp(p1, 0, 1, 0, 0, 1, 1)[1];
  const b = fanAirOnProp(strong, 0, 1, 0, 0, 1, 1)[1];
  assert.ok(Math.abs(b / a - 10) < 1e-9, "power scales the push");
});

// ---------------------------------------------------------------------------
// The size of a thrown prop
// ---------------------------------------------------------------------------

test("prop size: limits from HELLO or the stand-in's, mass with the cube, a crate hit sphere", () => {
  assert.ok(isPropTool(3) && isPropTool(4) && isPropTool(5) && !isPropTool(0) && !isPropTool(1));
  assert.deepEqual(propSizeLimits(3), { min: 0.25, max: 4 });
  assert.deepEqual(propSizeLimits(4), { min: 0.25, max: 2 });
  const hello = { prop_size: [0.25, 4], props: [{ kind: 2, size_max: 3, radius: 0.1, mass: 8 }] };
  assert.deepEqual(propSizeLimits(5, hello), { min: 0.25, max: 3 });
  assert.equal(clampPropSize(99, 4), 2);
  assert.equal(clampPropSize(Number.NaN, 3), 1);
  const s = propSpec(5, 2, hello);
  assert.equal(s.radius, 0.2);
  assert.equal(s.mass, 64);
  const c = propSpec(4, 2);
  assert.ok(Math.abs(c.hitRadius - 0.085 * 2 * 1.12) < 1e-12);
});

test("prop size: the slider is a log scale, [ and ] step through size 1, a save reads back", () => {
  const lim = { min: 0.25, max: 4 };
  assert.equal(propSizeToDial(0.25, lim), 0);
  assert.equal(propSizeToDial(4, lim), 1);
  assert.ok(Math.abs(propSizeToDial(1, lim) - 0.5) < 1e-12, "size 1 is in the middle of a ball's slider");
  assert.equal(dialToPropSize(0.5, lim), 1);
  let sz = 1;
  for (let i = 0; i < 3; i++) sz = stepPropSize(sz, 1, lim);
  for (let i = 0; i < 3; i++) sz = stepPropSize(sz, -1, lim);
  assert.equal(sz, 1, "three steps up and three down come back to 1");
  for (let i = 0; i < 40; i++) sz = stepPropSize(sz, 1, lim);
  assert.equal(sz, 4);
  assert.deepEqual(parsePropSizes('{"3": 2.5, "4": "x", "5": -1}'), { 3: 2.5, 4: 1, 5: 1 });
  assert.deepEqual(parsePropSizes("{broken"), { 3: 1, 4: 1, 5: 1 });
});

// ---------------------------------------------------------------------------
// The size grip and the strength arrow of a selected piece
// ---------------------------------------------------------------------------

const TUNE = { size: [0.5, 6], power: { fan: [0.05, 150], pad: [0.1, 4] } };
const ROOM = { min: [-1.2, 0, -0.8], max: [1.2, 2.6, 0.8] };

test("size grip: dragging the grip out makes a piece bigger, and the grip lands under the hand", () => {
  for (const kind of ["plank", "peg", "spikes", "pad", "fan"]) {
    const p = { kind, pos: [0, 1.2], angle: 0.3, length: kind === "fan" ? 0.24 : 0.6, size: 1 };
    const g = handlePoints(p, FALLBACK_KINDS, TUNE, ROOM)[HANDLE.SIZE];
    assert.ok(g, kind);
    assert.equal(handleAt(p, g, 0.02, FALLBACK_KINDS, TUNE, ROOM), HANDLE.SIZE, `${kind}: the grip is picked`);
    for (const want of [0.5, 2, 6]) {
      const q = sizeGripPoint({ ...p, size: want }, FALLBACK_KINDS, TUNE);
      const got = dragHandle(p, HANDLE.SIZE, q, FALLBACK_KINDS, { tune: TUNE }).size;
      assert.ok(Math.abs(got - want) < 0.011, `${kind}: grip at size ${want} gives ${got}`);
    }
    const far = dragHandle(p, HANDLE.SIZE, [0, 50], FALLBACK_KINDS, { tune: TUNE }).size;
    assert.equal(far, 6, `${kind}: the size holds at the safety limit`);
  }
});

test("size grip: a grip that would be outside the room goes to the other face", () => {
  const p = { kind: "plank", pos: [0, 2.58], angle: 0, length: 0.6, size: 3 };
  const g = sizeGripPoint(p, FALLBACK_KINDS, TUNE, ROOM);
  assert.ok(g[1] < 2.58, `under the plank at the ceiling: ${g}`);
  const free = sizeGripPoint({ ...p, pos: [0, 1.2] }, FALLBACK_KINDS, TUNE, ROOM);
  assert.ok(free[1] > 1.2);
});

test("strength arrow: a longer fan arrow is a stronger fan and it still aims the air", () => {
  const p = { kind: "fan", pos: [0, 0.2], angle: 0, length: 0.24, size: 1, power: 1 };
  const hs = handlePoints(p, FALLBACK_KINDS, TUNE, ROOM);
  assert.equal(hs[HANDLE.POWER], null, "a fan has its arrow at its aim handle");
  for (const want of [0.05, 1, 10, 150]) {
    const tip = handlePoints({ ...p, power: want }, FALLBACK_KINDS, TUNE, ROOM)[HANDLE.END1];
    const got = dragHandle(p, HANDLE.END1, tip, FALLBACK_KINDS, { tune: TUNE });
    assert.ok(Math.abs(got.power - want) / want < 0.06, `arrow of power ${want} gives ${got.power}`);
    assert.ok(Math.abs(got.angle) < 1e-9, "the same aim");
  }
  const turned = dragHandle(p, HANDLE.END1, [0.5, 0.2], FALLBACK_KINDS, { tune: TUNE });
  assert.ok(Math.abs(turned.angle + Math.PI / 2) < 1e-3, "the arrow turns the fan");
  assert.equal(dragHandle(p, HANDLE.END1, [0, 99], FALLBACK_KINDS, { tune: TUNE }).power, 150);
});

test("strength arrow: a pad's arrow stays square to its face and sets its kick", () => {
  const p = { kind: "pad", pos: [0, 0.05], angle: 0, length: 0.6, size: 1, power: 1 };
  const tip = handlePoints({ ...p, power: 3 }, FALLBACK_KINDS, TUNE, ROOM)[HANDLE.POWER];
  assert.ok(Math.abs(tip[0]) < 1e-12 && tip[1] > 0.05);
  const got = dragHandle(p, HANDLE.POWER, [0.4, tip[1]], FALLBACK_KINDS, { tune: TUNE });
  assert.ok(Math.abs(got.power - 3) < 0.15, `a hand to the side counts only its height: ${got.power}`);
  assert.equal(got.angle, 0);
  assert.equal(dragHandle(p, HANDLE.POWER, [0, -5], FALLBACK_KINDS, { tune: TUNE }).power, 0.1);
});

test("size: a segment keeps its ends, a fan and a peg grow as a whole", () => {
  assert.equal(pieceRadius({ kind: "plank", size: 3 }), FALLBACK_KINDS.plank.r * 3);
  const lim = tuneLimits(null);
  assert.deepEqual(lim.size, [0.5, 6]);
  assert.deepEqual(tuneLimits({ size: [0.4, 9], power: { fan: [0.1, 99] } }).power.fan, [0.1, 99]);
  const fp = flightPieces([{ kind: "plank", pos: [0, 1], angle: 0, length: 0.6, size: 4 }, { kind: "fan", pos: [0, 0], angle: 0, length: 0.24, size: 4 }], FALLBACK_KINDS);
  assert.equal(fp[0].hl, 0.3);
  assert.ok(Math.abs(fp[1].hl - 0.48) < 1e-12);
});

test("save: size and power make the round trip, and a save of before reads the same", () => {
  const scene = {
    room: { min: [-2.4, 0, -0.8], max: [2.4, 2.6, 0.8] },
    pieces: [
      { kind: "fan", pos: [0, 0.1], angle: 0.2, length: 0.24, size: 3, power: 40 },
      { kind: "plank", pos: [1, 1], angle: 0, length: 0.6, size: 1 },
      { kind: "pad", pos: [-1, 0.05], angle: 0, length: 0.6, size: 1, power: 1 },
    ],
  };
  const save = buildSaveFromScene(scene);
  assert.deepEqual(save.pieces[0], { kind: "fan", pos: [0, 0.1], angle: 0.2, length: 0.24, size: 3, power: 40 });
  assert.deepEqual(save.pieces[1], { kind: "plank", pos: [1, 1], angle: 0, length: 0.6 }, "size 1 is left out");
  assert.deepEqual(save.pieces[2], { kind: "pad", pos: [-1, 0.05], angle: 0, length: 0.6 });
  const back = parseSave(JSON.stringify(save));
  assert.deepEqual(back.pieces, save.pieces);
  const old = parseSave(JSON.stringify({ v: 1, room: { width: 2.4, height: 1.5 }, pieces: [{ kind: "pad", pos: [0, 0.05], angle: 0, length: 0.6 }] }));
  assert.deepEqual(old.pieces[0], { kind: "pad", pos: [0, 0.05], angle: 0, length: 0.6 });
  const bad = parseSave(JSON.stringify({ v: 1, room: { width: 2.4, height: 1.5 }, pieces: [{ kind: "fan", pos: [0, 0.1], size: -2, power: "x" }] }));
  assert.deepEqual(bad.pieces[0], { kind: "fan", pos: [0, 0.1], angle: 0, length: 0 }, "a bad size or power is left out");
});
