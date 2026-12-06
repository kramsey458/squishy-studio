import test from "node:test";
import assert from "node:assert/strict";

import {
  BladeTrailBuffer,
  HealTransitionState,
  ParticlePool,
  ShockwavePool,
} from "../../client/src/vfx_logic.js";

test("ParticlePool scales tear bursts by area, obeys fixed capacity, and decays cleanly", () => {
  const pool = new ParticlePool(32, 123);
  const nSmall = pool.spawnTearBurst([0, 0.25, 0], [1, 0, 0], 0.001, 0xff7f5c, 0xc92a49);
  const nLarge = pool.spawnTearBurst([0, 0.25, 0], [1, 0, 0], 0.015, 0xff7f5c, 0xc92a49);
  assert.ok(nLarge > nSmall, `Expected larger tear area to spawn more particles (${nLarge} vs ${nSmall})`);
  assert.ok(pool.activeCount <= 32, "Pool must never exceed fixed capacity");

  // Step through gravity and room floor clamping until all particles expire
  for (let step = 0; step < 90; step++) {
    pool.step(1 / 60, [0, -9.81, 0], [-1.2, 0, -0.8], [1.2, 1.5, 0.8]);
    for (let i = 0; i < pool.capacity; i++) {
      if (pool.active[i]) {
        assert.ok(pool.pos[i * 3 + 1] >= 0, "Particles stay above room floor");
      }
    }
  }
  assert.equal(pool.activeCount, 0, "All particles should expire cleanly");
});

test("ParticlePool sliver puffs inherit sliver velocity and tool/prop/heal bursts work", () => {
  const pool = new ParticlePool(64, 99);
  const nSliver = pool.spawnSliverPuff([0.1, 0.2, 0.0], [2.0, 1.0, 0.0], 0.0003);
  assert.ok(nSliver >= 10);
  // Check mean X velocity is positively biased by sliver velocity
  let sumVx = 0;
  let cnt = 0;
  for (let i = 0; i < pool.capacity; i++) {
    if (pool.active[i]) {
      sumVx += pool.vel[i * 3];
      cnt++;
    }
  }
  assert.ok(cnt > 0 && sumVx / cnt > 0.4, "Sliver puff should inherit sliver mean velocity");

  pool.clear();
  assert.ok(pool.spawnHealSwirl([0, 0.2, 0]) >= 20);
  assert.ok(pool.spawnPropEffect([0.2, 0.3, 0], 0xef4444, false) >= 8);
  assert.ok(pool.spawnToolBurst(16, [0, 0.2, 0], [0, 1, 0], 0.9) >= 16);
  assert.ok(pool.activeCount <= 64);
});

test("ShockwavePool manages simultaneous rings and expires them cleanly", () => {
  const sw = new ShockwavePool(4);
  sw.spawn([0, 0.2, 0], [0, 1, 0], 0.45, 0.3, 0x38bdf8, true);
  sw.spawn([0.1, 0.2, 0], [1, 0, 0], 0.2, 0.2, 0xfbbf24, false);
  assert.equal(sw.step(0.05), 2);
  assert.equal(sw.step(0.2), 1);
  assert.equal(sw.step(0.2), 0);
});

test("HealTransitionState drives heal sweep and STATUS busy transition smoothly", () => {
  const hs = new HealTransitionState();
  hs.triggerHeal([0, 0.2, 0]);
  const mid = hs.step(0.36);
  assert.equal(mid.visible, true);
  assert.ok(mid.ringOpacity > 0.7);
  assert.ok(mid.emissivePulse > 0.1);
  assert.ok(mid.sweepY > 0.15);

  const end = hs.step(0.5);
  assert.equal(end.visible, false);

  // STATUS busy -> glow active -> STATUS ready triggers brief settle sweep
  hs.setBusy(true);
  const b1 = hs.step(0.15);
  assert.equal(b1.visible, true);
  assert.ok(b1.busyGlow > 0.1);
  hs.setBusy(false);
  const b2 = hs.step(0.05);
  assert.equal(b2.visible, true);
  assert.equal(hs.healActive, true);
});

test("BladeTrailBuffer culls nearby points, shifts ring at capacity, and fades out", () => {
  const trail = new BladeTrailBuffer(6);
  assert.equal(trail.pushPoint(0, 0, 0), true);
  assert.equal(trail.pushPoint(0.001, 0, 0), false); // too close
  for (let i = 1; i <= 8; i++) {
    trail.pushPoint(i * 0.05, 0.2, 0);
  }
  assert.equal(trail.count, 6);
  trail.endStroke();
  trail.step(0.2);
  assert.equal(trail.count, 6);
  trail.step(0.25);
  assert.equal(trail.count, 0);
});
