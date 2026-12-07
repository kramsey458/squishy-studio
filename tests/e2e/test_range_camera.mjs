/**
 * The Range cameras (client/src/range_camera.js), with no WebGL.
 *
 * G5 (side scroll) by construction, on 20 flights of a ballistic body with
 * drag and bounces, frame times with jitter:
 * - roll, pitch and FOV: the camera only moves along x and y (checked here),
 *   its orientation is the room view's (client/src/range_mode.js).
 * - |a| <= 6 m/s2 and |jerk| <= 30 m/s3 for the vector of the two axes.
 * - the x speed never changes sign during a run (forward only).
 * The share of frames with Boop in the middle 60 % of the width is printed:
 * the browser job tests/tools_mac/jobs/range_run.cjs measures it on real runs.
 *
 * G6 (experimental views): the up vector is the world up (level horizon) and
 * the view direction turns at most 90 deg/s, also when Boop tumbles.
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

/** A flight: ballistic with quadratic drag and bounces (restitution 0.45, friction). */
function flight(seed) {
  const r = rng(seed);
  const speed = 4 + r() * 26;
  const ang = ((10 + r() * 50) * Math.PI) / 180;
  let x = 0.6;
  let y = 0.25;
  let vx = speed * Math.cos(ang);
  let vy = speed * Math.sin(ang);
  const k = 0.004 + r() * 0.004; // drag / mass (1/m)
  const pts = [];
  let t = 0;
  // 0.4 s in the room before the launch (Boop at rest)
  for (let i = 0; i < 24; i++) pts.push({ t: (t += 1 / 60), x: 0.6, y: 0.25, vx: 0, run: false });
  let run = false;
  for (let i = 0; i < 60 * 14; i++) {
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
    if (x > 1.2) run = true;
    pts.push({ t, x, y, vx, run });
    if (run && Math.hypot(vx, vy) < 0.05 && y <= 0.2001) break;
  }
  return pts;
}

test("G5: the side scroll keeps its limits on 20 flights (by construction)", () => {
  const VIEW_W = 3.0;
  const VIEW_H = 1.9;
  let worst = { a: 0, j: 0 };
  let framed = 0;
  let frames = 0;
  for (let seed = 1; seed <= 20; seed++) {
    const r = rng(seed * 7);
    const cam = new SideScrollCamera();
    cam.reset(VIEW_W, VIEW_H);
    const pts = flight(seed);
    let prevA = null;
    let prevT = null;
    let minV = 0;
    let started = false;
    for (const p of pts) {
      // frame time with jitter (40 to 75 Hz)
      const dt = 1 / (40 + r() * 35);
      cam.update(dt, { dx: p.x - 0.0, dy: p.y - 0.6, vx: p.vx, run: p.run });
      const st = cam.state;
      const a = Math.hypot(st.ax, st.ay);
      worst.a = Math.max(worst.a, a);
      if (prevA) {
        const j = Math.hypot(st.ax - prevA[0], st.ay - prevA[1]) / dt;
        worst.j = Math.max(worst.j, j);
      }
      prevA = [st.ax, st.ay];
      prevT = p.t;
      if (p.run) started = true;
      if (started) {
        minV = Math.min(minV, st.vx);
        frames++;
        const u = (p.x - st.x - 0.0) / VIEW_W + 0.5;
        if (u >= 0.2 && u <= 0.8) framed++;
      }
    }
    assert.ok(prevT > 0);
    assert.ok(minV >= 0, `seed ${seed}: the track went backward (${minV})`);
  }
  assert.ok(worst.a <= SIDE.aMax + 1e-9, `acceleration ${worst.a}`);
  assert.ok(worst.j <= SIDE.jMax + 1e-6, `jerk ${worst.j}`);
  const share = framed / Math.max(1, frames);
  console.log(
    `side scroll: max |a| ${worst.a.toFixed(3)} m/s2, max |j| ${worst.j.toFixed(2)} m/s3, ` +
      `Boop in the middle 60 %: ${(share * 100).toFixed(1)} % of ${frames} frames (synthetic flights)`
  );
});

test("G5: the side scroll does not move while Boop stays in the room", () => {
  const cam = new SideScrollCamera();
  cam.reset(3, 2);
  for (let i = 0; i < 600; i++) {
    // Boop thrown around inside the room (x -1.1 .. 1.1), no run
    const x = Math.sin(i * 0.11) * 1.1;
    const out = cam.update(1 / 60, { dx: x, dy: 0.2 + Math.abs(Math.sin(i * 0.07)) * 0.5, vx: Math.cos(i * 0.11) * 7, run: false });
    assert.equal(out.x, 0);
    assert.ok(Math.abs(out.y) < 1e-9);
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
