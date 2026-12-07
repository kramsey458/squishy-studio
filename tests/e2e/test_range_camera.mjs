/**
 * The Range cameras (client/src/range_camera.js), with no WebGL.
 *
 * Side scroll, on 20 slingshot flights (12 to 40 m/s, 10 to 80 degrees) with
 * drag and bounces, frame times with jitter:
 * - Boop is on the screen in every frame (the rule of 2026-12-07).
 * - After the ease-in (0.35 s) Boop sits at 35 % of the width from the left.
 * - The camera only translates and moves back along its view direction, so
 *   roll, pitch and FOV cannot change (checked in range_mode.js: the target
 *   keeps the room view's direction).
 * - In the room (no run) the camera does not move.
 *
 * Experimental views: the up vector is the world up (level horizon) and the
 * view direction turns at most 90 deg/s, also when Boop tumbles.
 */

import assert from "node:assert/strict";
import test from "node:test";

import {
  CHASE,
  ChaseCamera,
  SIDE,
  SideScrollCamera,
  VIEW_LABELS,
  nextView,
  turnToward,
} from "../../client/src/range_camera.js";

/** A small deterministic random source. */
function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

/** A slingshot flight from the room: ballistic with quadratic drag and bounces. */
function flight(seed) {
  const r = rng(seed);
  const speed = 12 + r() * 28;
  const ang = ((10 + r() * 70) * Math.PI) / 180;
  let x = 0;
  let y = 0.25;
  let vx = speed * Math.cos(ang);
  let vy = speed * Math.sin(ang);
  const k = 0.004 + r() * 0.004; // drag / mass (1/m)
  const pts = [];
  let t = 0;
  // 0.4 s in the room before the launch (Boop at rest)
  for (let i = 0; i < 24; i++) pts.push({ t: (t += 1 / 60), x: 0, y: 0.25, run: false });
  for (let i = 0; i < 60 * 20; i++) {
    const dt = 1 / 300;
    for (let k5 = 0; k5 < 5; k5++) {
      const v = Math.hypot(vx, vy);
      vx -= k * v * vx * dt;
      vy -= (9.81 + k * v * vy) * dt;
      x += vx * dt;
      y += vy * dt;
      if (y < 0.2) {
        y = 0.2;
        if (vy < 0) vy = -vy * 0.45;
        vx *= 0.8;
        if (Math.abs(vy) < 0.4) vy = 0;
      }
    }
    t += 1 / 60;
    pts.push({ t, x, y, run: true });
    if (Math.hypot(vx, vy) < 0.05 && y <= 0.2001) break;
  }
  return pts;
}

// The room view of a phone and of a desktop: width and height at z = 0, its centre, the floor at y = 0
const VIEWS = [
  { W: 2.7, H: 5.6, cx: 0, cy: 1.4 },
  { W: 4.6, H: 2.6, cx: 0, cy: 0.75 },
];

test("side scroll: Boop on the screen in every frame, at 35 % after the ease-in", () => {
  let frames = 0;
  let worstAim = 0;
  let maxZoom = 1;
  let maxZoomRate = 0;
  for (const V of VIEWS) {
    const floorV = 0.5 + (0 - V.cy) / V.H;
    for (let seed = 1; seed <= 20; seed++) {
      const r = rng(seed * 7);
      const cam = new SideScrollCamera();
      cam.reset(V.W, V.H);
      let prevZ = 1;
      for (const p of flight(seed)) {
        const dt = 1 / (40 + r() * 35); // 40 to 75 Hz
        const out = cam.update(dt, { dx: p.x - V.cx, h: p.y, floorV, floorOffset: V.cy, run: p.run });
        const z = out.zoom;
        const u = 0.5 + (p.x - (V.cx + out.x)) / (V.W * z);
        const v = 0.5 + (p.y - (V.cy + out.y)) / (V.H * z);
        assert.ok(u >= 0 && u <= 1 && v >= 0 && v <= 1, `seed ${seed}: Boop off the screen (u ${u}, v ${v})`);
        // the floor stays where it is in the room view
        const vFloor = 0.5 + (0 - (V.cy + out.y)) / (V.H * z);
        assert.ok(Math.abs(vFloor - floorV) < 1e-9);
        if (p.run && cam.state.t > SIDE.easeS) worstAim = Math.max(worstAim, Math.abs(u - SIDE.aimFrac));
        maxZoom = Math.max(maxZoom, z);
        maxZoomRate = Math.max(maxZoomRate, Math.abs(z - prevZ) / dt / z);
        prevZ = z;
        frames++;
      }
    }
  }
  assert.ok(worstAim < 1e-9, `Boop away from its place: ${worstAim}`);
  console.log(
    `side scroll: ${frames} frames, Boop always on screen, at ${SIDE.aimFrac * 100} % after ${SIDE.easeS} s; ` +
      `zoom up to ${maxZoom.toFixed(1)}, fastest zoom change ${(maxZoomRate * 100).toFixed(0)} % per s`
  );
});

test("side scroll: the camera does not move while Boop stays in the room", () => {
  const cam = new SideScrollCamera();
  cam.reset(3, 2);
  for (let i = 0; i < 600; i++) {
    const x = Math.sin(i * 0.11) * 1.1;
    const out = cam.update(1 / 60, { dx: x, h: Math.abs(Math.sin(i * 0.07)) * 0.5, floorV: 0.1, floorOffset: 0.8, run: false });
    assert.equal(out.x, 0);
    assert.equal(out.y, 0);
    assert.equal(out.zoom, 1);
  }
});

function tumble(seed) {
  const r = rng(seed);
  const pts = [];
  let x = 0;
  let y = 1;
  let z = 0;
  let vx = 8 + r() * 10;
  let vy = 6;
  let vz = 0;
  for (let i = 0; i < 600; i++) {
    const dt = 1 / 60;
    vy -= 9.81 * dt;
    x += vx * dt;
    y += vy * dt;
    z += vz * dt;
    if (y < 0.2) {
      y = 0.2;
      vy = Math.abs(vy) * 0.6;
      vx = -vx * 0.7 + (r() - 0.5) * 4; // hard bounces back and sideways
      vz = (r() - 0.5) * 6;
    }
    // the head spins fast (a tumble)
    const a = i * 0.9;
    const headFwd = [Math.cos(a), Math.sin(a * 1.3), Math.sin(a)];
    pts.push({ com: [x, y, z], vel: [vx, vy, vz], head: [x, y + 0.15, z], headFwd });
  }
  return pts;
}

for (const mode of ["behind", "eyes"]) {
  test(`G6: "${mode}" keeps a level horizon and turns at most 90 deg/s`, () => {
    let worstTurn = 0;
    let worstRoll = 0;
    let worstPitch = 0;
    for (let seed = 1; seed <= 10; seed++) {
      const cam = new ChaseCamera();
      let prev = null;
      for (const p of tumble(seed)) {
        const out = cam.update(1 / 60, mode, p);
        assert.deepEqual(out.up, [0, 1, 0]);
        // roll: the right vector (dir x up) has no vertical part
        const d = out.dir;
        const right = [d[1] * 0 - d[2] * 1, d[2] * 0 - d[0] * 0, d[0] * 1 - d[1] * 0];
        const rl = Math.hypot(...right);
        const roll = rl > 1e-9 ? Math.abs(Math.asin(right[1] / rl)) : 0;
        worstRoll = Math.max(worstRoll, (roll * 180) / Math.PI);
        worstPitch = Math.max(worstPitch, (Math.abs(Math.asin(d[1])) * 180) / Math.PI);
        if (prev) {
          const dot = Math.max(-1, Math.min(1, prev[0] * d[0] + prev[1] * d[1] + prev[2] * d[2]));
          worstTurn = Math.max(worstTurn, ((Math.acos(dot) * 180) / Math.PI) * 60);
        }
        prev = d.slice();
      }
    }
    assert.ok(worstRoll <= 1.0, `roll ${worstRoll}`);
    assert.ok(worstTurn <= CHASE.maxTurnDegS * 1.001, `turn ${worstTurn} deg/s`);
    assert.ok(worstPitch <= CHASE.pitchMaxDeg + 1e-6, `pitch ${worstPitch}`);
    console.log(`${mode}: max turn ${worstTurn.toFixed(1)} deg/s, roll ${worstRoll.toFixed(3)} deg, pitch ${worstPitch.toFixed(1)} deg`);
  });
}

test("turnToward never turns more than its step", () => {
  const out = turnToward([1, 0, 0], [-1, 0, 0], 0.1);
  const ang = Math.acos(out[0]);
  assert.ok(Math.abs(ang - 0.1) < 1e-6);
});

test("the view button order: Side, Behind, Eyes (Range); Room, Behind, Eyes (sandbox)", () => {
  assert.equal(nextView("side", true), "behind");
  assert.equal(nextView("behind", true), "eyes");
  assert.equal(nextView("eyes", true), "side");
  assert.equal(nextView("room", false), "behind");
  assert.equal(nextView("eyes", false), "room");
  for (const k of ["side", "room", "behind", "eyes"]) assert.ok(VIEW_LABELS[k]);
});
