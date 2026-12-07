// SPDX-License-Identifier: Apache-2.0
// Pure Node unit tests for client/src/webgpu/range_measures.js (no GPU required).

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  ImpactSlowMotionPacer,
  KinematicBarrierController,
  LimbTearTracker,
  MovingLauncherSurface,
  PartCrushTracker,
  computeLimbStretchRatios,
  effectiveCrushLimits,
  effectiveTearLimits,
} from "../../client/src/webgpu/range_measures.js";

function approx(a, b, tol = 1e-6, msg = "") {
  assert.ok(Math.abs(a - b) <= tol, `${msg}: expected ${a} ~= ${b} (tol ${tol})`);
}

// 1. ImpactSlowMotionPacer: smooth ramp-in, converged split, hard GPU cap, smooth ramp-out, zero camera move
for (const speed of [20, 40, 64]) {
  const pacer = new ImpactSlowMotionPacer({
    baseDt: 1 / 300,
    tickHz: 60,
    baseSubsteps: 5,
    maxImpactSubstepsPerFrame: 4,
  });
  let xMax = 0.0;
  let vx = speed;
  const wallX = 3.0;
  let minScale = 1.0;
  let maxImpactSubs = 0;
  let hitOccurred = false;
  let contactSplit = 1;

  let contactFrames = 0;
  for (let f = 0; f < 60; f++) {
    const inContact = xMax >= wallX - 0.005 && contactFrames < 4;
    const plan = pacer.planFrame({
      aabb: { min: [xMax - 0.3, 0.8, -0.1], max: [xMax, 1.2, 0.1] },
      vmin: [vx, 0, 0],
      vmax: [vx, 0, 0],
      surfaces: [{ axis: "x", pos: wallX, dir: 1 }],
      inContact,
    });
    assert.equal(plan.cameraMoved, false, "camera must never move for slow-motion");
    assert.ok(plan.nSubsteps <= 5, `frame ${f} subs ${plan.nSubsteps} exceeded base budget`);
    if (plan.curSplit > 1) {
      assert.ok(plan.nSubsteps <= 4, `impact frame ${f} subs ${plan.nSubsteps} exceeded impact budget 4`);
    }
    if (plan.timeScale < minScale) minScale = plan.timeScale;
    if (inContact) {
      hitOccurred = true;
      contactFrames += 1;
      contactSplit = Math.max(contactSplit, plan.curSplit);
      maxImpactSubs = Math.max(maxImpactSubs, plan.nSubsteps);
      assert.ok(speed * plan.dtSub <= 0.034 + 1e-9, `contact disp ${speed * plan.dtSub} > 34 mm at ${speed} m/s`);
      if (contactFrames >= 4) vx = -speed * 0.25;
    } else if (!hitOccurred) {
      xMax = Math.min(wallX, xMax + vx * plan.simDt);
    } else {
      xMax += vx * plan.simDt;
    }
  }
  assert.ok(hitOccurred, `expected hit at ${speed} m/s`);
  assert.ok(minScale < 1.0, `expected slow-mo at ${speed} m/s`);
  assert.equal(pacer.timeScale, 1.0, `expected smooth return to 1.0x at ${speed} m/s`);
  assert.ok(maxImpactSubs <= 4, `maxImpactSubs=${maxImpactSubs} at ${speed} m/s`);
  assert.equal(contactSplit, pacer.requiredSplitForSpeed(speed), `locked split at ${speed} m/s`);
}

// 2. PartCrushTracker: 1-substep spike immunity & slow-motion rate invariance
{
  const spikeTracker = new PartCrushTracker({ windowSec: 0.050 });
  // One giant 500 J/kg spike for 1/300 s, then zeros for 0.10 s
  spikeTracker.push(1 / 300, [500, 0, 0, 0, 0, 0, 0]);
  for (let i = 0; i < 30; i++) spikeTracker.push(1 / 300, [0, 0, 0, 0, 0, 0, 0]);
  const ev = spikeTracker.evaluate();
  approx(ev.peak50ms.head, 500 * (1 / 300) / 0.050, 1e-6, "single substep spike diluted over 50 ms");
  assert.equal(ev.whole, true, "single substep spike must not knock out Boop");

  // Rate invariance: same triangular energy pulse sampled at 60 Hz vs 2100 Hz
  const pulse = (t) => (t >= 0.02 && t <= 0.08 ? 120.0 * Math.sin(Math.PI * (t - 0.02) / 0.06) : 0.0);
  const runRate = (hz) => {
    const tr = new PartCrushTracker({ windowSec: 0.050 });
    const dt = 1 / hz;
    for (let k = 0; k < Math.round(0.15 * hz); k++) {
      const e = pulse((k + 0.5) * dt);
      tr.push(dt, [e, e * 0.5, 0, 0, 0, 0, 0]);
    }
    return tr.snapshot().peak50ms.head;
  };
  const m300 = runRate(300);
  const m2100 = runRate(2100);
  approx(m300, m2100, 0.25, "50 ms crush mean invariant under 7x slow-mo substep rate");

  // Gear multiplier checks
  const bare = effectiveCrushLimits({});
  const h1 = effectiveCrushLimits({ helmet: 1, chestPad: 2, kneepads: 1 });
  approx(h1.head, bare.head * 1.6, 1e-6, "helmet tier 1");
  approx(h1.torso, bare.torso * 2.4, 1e-6, "chest pad tier 2");
  approx(h1.pelvis, bare.pelvis * 2.4, 1e-6, "chest pad protects pelvis");
  approx(h1.leg_l, bare.leg_l * 1.6, 1e-6, "kneepads tier 1");
}

// 3. LimbTearTracker: 33 ms continuous hold check + real boop_mesh.json bones check
{
  const tear = new LimbTearTracker({}, { holdSec: 0.033 });
  // Brief 20 ms spike at 2.1x -> must NOT pop
  for (let i = 0; i < 6; i++) tear.pushRatios(1 / 300, { arm_l: 2.1, arm_r: 1.0, leg_l: 1.0, leg_r: 1.0 });
  for (let i = 0; i < 15; i++) tear.pushRatios(1 / 300, { arm_l: 1.0, arm_r: 1.0, leg_l: 1.0, leg_r: 1.0 });
  assert.equal(tear.evaluate().whole, true, "20 ms spike below 33 ms hold must not pop");
  assert.ok(tear.peakHeld.arm_l <= 1.001);

  // Sustained 1.82x on leg_l for 40 ms -> pops bare leg (> 1.75), survives with kneepads 1 (2.80)
  for (let i = 0; i < 12; i++) tear.pushRatios(1 / 300, { arm_l: 1.0, arm_r: 1.0, leg_l: 1.82, leg_r: 1.0 });
  const bareEv = tear.evaluate({});
  assert.equal(bareEv.whole, false);
  assert.deepEqual(bareEv.poppedLimbs, ["leg_l"]);
  const kpEv = tear.evaluate({ kneepads: 1 });
  assert.equal(kpEv.whole, true);
  approx(effectiveTearLimits({ kneepads: 2 }).leg_l, 1.75 * 2.4, 1e-6, "kneepads 2 tear limit");

  // Verify computeLimbStretchRatios on real boop_mesh.json if present
  const metaPath = path.resolve("out/bundle/boop_mesh.json");
  const binPath = path.resolve("out/bundle/boop_mesh.bin");
  if (fs.existsSync(metaPath) && fs.existsSync(binPath)) {
    const meta = JSON.parse(fs.readFileSync(metaPath, "utf8"));
    const bin = fs.readFileSync(binPath);
    const restInfo = meta.arrays.rest;
    const rest = new Float32Array(bin.buffer, bin.byteOffset + restInfo.byteOffset, restInfo.byteLength / 4);
    const rRest = computeLimbStretchRatios(rest, meta.limb_bones);
    for (const l of ["arm_l", "arm_r", "leg_l", "leg_r"]) {
      approx(rRest[l], 1.0, 1e-5, `rest bone ratio ${l}`);
    }
    const scaled = new Float32Array(rest.length);
    for (let i = 0; i < rest.length; i++) scaled[i] = rest[i] * 1.5;
    const rScaled = computeLimbStretchRatios(scaled, meta.limb_bones);
    for (const l of ["arm_l", "arm_r", "leg_l", "leg_r"]) {
      approx(rScaled[l], 1.5, 1e-5, `1.5x scaled bone ratio ${l}`);
    }
  }
}

// 4. MovingLauncherSurface: sling vs 0.30 m cannon kinematics
{
  const sling = new MovingLauncherSurface({ kind: "sling", targetSpeed: 26, strokeM: 1.80, startD: -0.2 });
  const cannon = new MovingLauncherSurface({ kind: "cannon", targetSpeed: 26, strokeM: 0.30, startD: -0.2 });
  approx(cannon.peakAccel / sling.peakAccel, 6.0, 1e-6, "cannon 0.30m has 6x peak accel of 1.80m sling");
  approx(cannon.displacementAt(0), 0, 1e-9);
  approx(cannon.displacementAt(cannon.durationSec), 0.30, 1e-9);
  const pMid = cannon.pusherVecForSubstep(cannon.durationSec * 0.5, 1 / 1200);
  assert.ok(pMid[1] === 1 && pMid[2] === 0 && pMid[3] > 0, "active horizontal pusher");
  const pEnd = cannon.pusherVecForSubstep(cannon.durationSec + 1e-4, 1 / 1200);
  assert.deepEqual(pEnd, [0, 0, 0, 0], "pusher detaches cleanly after stroke");
}

// 5. KinematicBarrierController: clears on exact substep reaching impulseNeedNs
{
  const bar = new KinematicBarrierController({ box: [12.0, 12.25, 0.0, 3.0], impulseNeedNs: 45.0, faceMode: "+x" });
  const dt = 1 / 1200;
  let breakStep = null;
  for (let s = 1; s <= 20; s++) {
    const r = bar.observeSubstep({ barrierForce: [6000, 0, 6000], dt, substepIndex: s, simTime: s * dt });
    if (r.brokeNow) {
      breakStep = s;
      assert.deepEqual(r.activeBox, [0, 0, 0, 0]);
    }
  }
  assert.equal(breakStep, 9, "9 * 6000 * (1/1200) = 45.0 N*s breaks on exact substep 9");
  assert.equal(bar.broken, true);
  assert.equal(bar.breakSubstep, 9);
}

console.log("PASS: test_webgpu_range_measures.mjs (all assertions passed)");
