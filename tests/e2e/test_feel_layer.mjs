/**
 * Node unit tests for the Squishy Studio Impact Feel Layer (Part B).
 *
 * Covers:
 * - Impulse -> strength -> directional camera kick (not random noise), FOV pull, Dutch roll, lead-follow
 * - Impulse -> particle counts & normal-oriented ejection
 * - Impulse & speed -> audio loudness, sub-thump, wet slap, size pitch scaling
 * - Latency-safe HitStopController (never during drag/grab, <= 42 ms cap, cooldown, instant cancel)
 * - Fixed-capacity pooling under 1,000 impacts (zero growth, zero NaN, clean decay)
 * - prefers-reduced-motion path (zero camera kick, FOV pull, roll, hit-stop, vignette)
 * - Grounding contact shadow tightening/darkening with height & gravity flip/zero-g
 * - Honest surface strain & wobble energy in SurfaceBuffers (zero vertex displacement)
 * - Face anticipation brace + post-heavy-impact dazed recovery
 * - Local 0.25x ImpactReplayBuffer capture & playback
 */

import assert from "node:assert/strict";
import test from "node:test";

import {
  computeImpactLoudness,
  computeImpactSlapGain,
  computeImpactSubGain,
  computeSizePitchScale,
} from "../../client/src/audio.js";
import { BuddyFaceController } from "../../client/src/face_logic.js";
import {
  CameraFeelRig,
  DECAL_KIND,
  HitStopController,
  ImpactDecalPool,
  ImpactReplayBuffer,
  ImpactStarPool,
  MAX_HITSTOP_MS,
  MAX_IMPACT_DECALS,
  MAX_IMPACT_STARS,
  MAX_MOTION_TRAIL_POINTS,
  MotionTrailBuffer,
  RoomShockState,
  VignettePulseState,
  classifyImpactStrength,
  computeContactShadowParams,
  computeImpactAnticipation,
  computeImpactParticleCount,
  createDefaultFeelSettings,
} from "../../client/src/feel_logic.js";
import { SurfaceBuffers } from "../../client/src/normals.js";
import { EVENT_TYPE } from "../../client/src/protocol.js";
import { MAX_PARTICLES, MAX_SHOCKWAVES, ParticlePool, ShockwavePool } from "../../client/src/vfx_logic.js";

test("Impulse -> strength, particle counts, and audio loudness rise monotonically", () => {
  const impulses = [0.1, 0.5, 1.8, 5.0, 12.0];
  const speeds = [0.6, 1.8, 3.6, 5.8, 8.2];

  let prevS = -1;
  let prevP = -1;
  let prevL = -1;
  let prevSub = -1;
  let prevSlap = -1;

  for (let i = 0; i < impulses.length; i++) {
    const s = classifyImpactStrength(impulses[i], speeds[i]);
    const p = computeImpactParticleCount(s, 1.0, false);
    const l = computeImpactLoudness(impulses[i], speeds[i]);
    const sub = computeImpactSubGain(impulses[i]);
    const slap = computeImpactSlapGain(speeds[i], 0.5);

    assert.ok(s > prevS, `strength must rise: ${s} > ${prevS}`);
    assert.ok(p > prevP, `particle count must rise: ${p} > ${prevP}`);
    assert.ok(l > prevL, `audio loudness must rise: ${l} > ${prevL}`);
    assert.ok(sub > prevSub, `sub-bass gain must rise: ${sub} > ${prevSub}`);
    assert.ok(slap > prevSlap, `wet slap gain must rise: ${slap} > ${prevSlap}`);

    prevS = s;
    prevP = p;
    prevL = l;
    prevSub = sub;
    prevSlap = slap;
  }

  // Intensity 0 turns particle bursts off cleanly
  assert.equal(computeImpactParticleCount(0.95, 0.0, false), 0);

  // Smaller torn piece pitches higher than full-body Boop
  assert.ok(computeSizePitchScale(0.5) > computeSizePitchScale(1.0));
});

test("CameraFeelRig produces directional spring kick along -normal, FOV pull, Dutch roll, and lead-follow", () => {
  const cam = new CameraFeelRig();
  const settings = createDefaultFeelSettings(false);

  // 1. Floor hit (normal +Y) kicks camera downward (-Y) on first rendered frame (16.7 ms)
  const weakKick = cam.onImpact([0, 1, 0], 0.25, settings, false);
  cam.step(1 / 60, [0, 0.2, 0], [0, 0, 0], false, false, settings);
  const weakDispY = cam.offset[1];
  assert.ok(weakDispY < -0.001, `floor hit should kick camera along -Y, got ${weakDispY}`);
  assert.ok(Math.abs(cam.offset[0]) < 1e-6 && Math.abs(cam.offset[2]) < 1e-6, "kick must be directional, not random noise");

  // 2. Heavy floor slam produces strictly larger kick AND negative FOV pull-in
  cam.reset();
  const strongKick = cam.onImpact([0, 1, 0], 0.9, settings, false);
  assert.ok(strongKick > weakKick * 2.0);
  cam.step(1 / 60, [0, 0.2, 0], [0, 0, 0], false, false, settings);
  assert.ok(cam.offset[1] < weakDispY, "heavier impulse must yield larger displacement");
  assert.ok(cam.fovDelta < -0.1, `heavy hit should briefly pull FOV in, got ${cam.fovDelta}`);

  // 3. Right-wall slam (normal -X) kicks camera +X and applies lateral Dutch roll
  cam.reset();
  cam.onImpact([-1, 0, 0], 0.85, settings, false);
  cam.step(1 / 60, [1.0, 0.3, 0], [0, 0, 0], false, false, settings);
  assert.ok(cam.offset[0] > 0.002, `right-wall hit should kick camera +X, got ${cam.offset[0]}`);
  assert.ok(Math.abs(cam.rollDelta) > 0.001, `wall hit should apply subtle Dutch roll, got ${cam.rollDelta}`);

  // 4. Settles cleanly back to zero at rest
  for (let i = 0; i < 120; i++) {
    cam.step(1 / 60, [0, 0.2, 0], [0, 0, 0], false, false, settings);
  }
  assert.equal(cam.offset[0], 0);
  assert.equal(cam.offset[1], 0);
  assert.equal(cam.fovDelta, 0);
  assert.equal(cam.rollDelta, 0);

  // 5. Fast throw lead-follow biases targetOffset along velocity ONLY when not grabbed/acting
  cam.reset();
  for (let i = 0; i < 15; i++) {
    cam.step(1 / 60, [0.4, 0.4, 0], [7.5, 1.0, 0], false, false, settings);
  }
  assert.ok(cam.targetOffset[0] > 0.02, `throw lead-follow should lead +X, got ${cam.targetOffset[0]}`);

  // While grabbed, lead-follow settles back toward zero (never fights pointer drag)
  for (let i = 0; i < 90; i++) {
    cam.step(1 / 60, [0.4, 0.4, 0], [7.5, 1.0, 0], true, true, settings);
  }
  assert.ok(Math.abs(cam.targetOffset[0]) < 0.01);
});

test("HitStopController never triggers or holds during pointer drag or body grab, caps at 42 ms, and honors cooldown", () => {
  const hs = new HitStopController();
  const settings = createDefaultFeelSettings(false);

  // Never triggers while pointer is acting
  assert.equal(hs.trigger(1.0, true, false, settings), 0);
  assert.equal(hs.step(16.67, true, false), false);

  // Never triggers while any body is grabbed
  assert.equal(hs.trigger(1.0, false, true, settings), 0);
  assert.equal(hs.step(16.67, false, true), false);

  // Never triggers on light/medium hits below threshold
  assert.equal(hs.trigger(0.4, false, false, settings), 0);

  // Heavy ungrabbed slam triggers <= MAX_HITSTOP_MS (42 ms)
  const dur = hs.trigger(0.95, false, false, settings);
  assert.ok(dur >= 20 && dur <= MAX_HITSTOP_MS, `hit-stop duration must be in [20, ${MAX_HITSTOP_MS}], got ${dur}`);
  // Impact frame itself ALWAYS renders peak squash first (never freezes the pre-impact airborne frame!)
  assert.equal(hs.step(16.67, false, false), false, "impact frame must draw peak squash first");
  // Next frame holds that squashed impact pose
  assert.equal(hs.step(16.67, false, false), true, "frame after impact should hold peak squash");

  // Cooldown prevents consecutive hit-stop spam
  assert.equal(hs.trigger(1.0, false, false, settings), 0);

  // Immediate cancellation if player clicks mid-hold
  assert.equal(hs.step(16.67, true, false), false, "starting pointer act must cancel hold immediately");
  assert.equal(hs.remainingMs, 0);

  // After cooldown expires (> 350 ms), heavy slam can trigger again
  for (let i = 0; i < 25; i++) hs.step(16.67, false, false);
  assert.ok(hs.trigger(0.9, false, false, settings) > 0);
});

test("Reduced-motion path disables camera kick, FOV pull, roll, hit-stop, and vignette while keeping shadow", () => {
  const reduced = createDefaultFeelSettings(true);
  const cam = new CameraFeelRig();
  const hs = new HitStopController();
  const vig = new VignettePulseState();
  const shock = new RoomShockState();

  assert.equal(cam.onImpact([0, 1, 0], 1.0, reduced, false), 0);
  cam.step(1 / 60, [0.5, 0.5, 0], [8.0, 0, 0], false, false, reduced);
  assert.equal(cam.offset[0], 0);
  assert.equal(cam.offset[1], 0);
  assert.equal(cam.fovDelta, 0);
  assert.equal(cam.rollDelta, 0);
  assert.equal(cam.targetOffset[0], 0);

  assert.equal(hs.trigger(1.0, false, false, reduced), 0);
  assert.equal(vig.trigger(1.0, false, reduced), 0);
  assert.equal(vig.trigger(1.0, true, reduced), 0);

  shock.trigger([0, 0, 0], 1.0, 0xff7f5c, reduced);
  assert.equal(shock.lightIntensity, 0, "reduced motion suppresses light flash");
  assert.equal(shock.ceilingFlicker, 0, "reduced motion suppresses ceiling flicker");

  // Grounding contact shadow stays readable under reduced motion
  const sh = computeContactShadowParams(0.0, 0.4, 0.14, 0.0, 1.5, -9.81, 9.81, 0, reduced.intensity);
  assert.equal(sh.visible, true);
  assert.ok(sh.opacity >= 0.5);
});

test("All feel & VFX pools survive 1,000 consecutive impacts with zero growth, zero NaN, and clean decay", () => {
  const particles = new ParticlePool(MAX_PARTICLES, 999);
  const shockwaves = new ShockwavePool(MAX_SHOCKWAVES);
  const decals = new ImpactDecalPool(MAX_IMPACT_DECALS);
  const stars = new ImpactStarPool(MAX_IMPACT_STARS);
  const trail = new MotionTrailBuffer(MAX_MOTION_TRAIL_POINTS);

  for (let i = 0; i < 1000; i++) {
    const s = 0.2 + ((i * 37) % 80) / 100;
    const pos = [((i % 11) - 5) * 0.15, 0.0, ((i % 7) - 3) * 0.12];
    const normal = i % 3 === 0 ? [-1, 0, 0] : [0, 1, 0];
    particles.spawnImpactBurst(pos, normal, s, 1.5 + s * 6.0, 0xff7f5c, i % 4, 1.0, i % 5 === 0);
    shockwaves.spawn(pos, normal, 0.15 + s * 0.2, 0.28, 0xff7f5c, s > 0.7);
    decals.spawn(pos, normal, s, 0xff7f5c, DECAL_KIND.SPLAT, 1.0);
    stars.spawn(pos, normal, s, 0xffffff, 1.0);
    trail.pushPoint(pos[0] + i * 0.02, 0.3, pos[2], 5.5);

    if (i % 10 === 0) {
      particles.step(1 / 60, [0, -9.81, 0], [-1.2, 0, -0.8], [1.2, 1.5, 0.8]);
      shockwaves.step(1 / 60);
      decals.step(1 / 60);
      stars.step(1 / 60);
      trail.step(1 / 60);
    }

    // Hard capacity invariants
    assert.ok(particles.activeCount <= MAX_PARTICLES);
    assert.equal(particles.pos.length, MAX_PARTICLES * 3);
    assert.ok(decals.activeCount <= MAX_IMPACT_DECALS);
    assert.equal(decals.pos.length, MAX_IMPACT_DECALS * 3);
    assert.ok(stars.activeCount <= MAX_IMPACT_STARS);
    assert.ok(trail.count <= MAX_MOTION_TRAIL_POINTS);
  }

  // Verify zero NaN across pools
  for (let i = 0; i < particles.pos.length; i++) {
    assert.ok(Number.isFinite(particles.pos[i]), "particle position must be finite");
  }
  for (let i = 0; i < decals.pos.length; i++) {
    assert.ok(Number.isFinite(decals.pos[i]), "decal position must be finite");
  }

  // Advance 4 seconds -> everything decays cleanly back to 0 active
  for (let k = 0; k < 240; k++) {
    particles.step(1 / 60, [0, -9.81, 0], [-1.2, 0, -0.8], [1.2, 1.5, 0.8]);
    shockwaves.step(1 / 60);
    decals.step(1 / 60);
    stars.step(1 / 60);
    trail.step(1 / 60);
  }
  assert.equal(particles.activeCount, 0);
  assert.equal(decals.activeCount, 0);
  assert.equal(stars.activeCount, 0);
  assert.equal(trail.count, 0);
});

test("Contact shadow tightens and darkens near floor, widens on squash, flips in inverted gravity, hides in zero-g", () => {
  const high = computeContactShadowParams(0.85, 1.25, 0.14, 0.0, 1.5, -9.81, 9.81, 0, 1.0);
  const low = computeContactShadowParams(0.0, 0.40, 0.14, 0.0, 1.5, -9.81, 9.81, 0, 1.0);
  const squashed = computeContactShadowParams(0.0, 0.24, 0.21, 0.0, 1.5, -9.81, 9.81, 0.8, 1.0);

  assert.ok(low.opacity > high.opacity * 3.0, `contact shadow must darken near floor (${low.opacity} vs ${high.opacity})`);
  assert.ok(low.radius < high.radius, `contact shadow must tighten near floor (${low.radius} vs ${high.radius})`);
  assert.ok(squashed.radius > low.radius, "contact shadow must widen honestly when body squashes out");
  assert.ok(squashed.opacity > low.opacity, "impact pulse darkens contact shadow briefly");

  // Flipped gravity places shadow on ceiling
  const flipped = computeContactShadowParams(1.10, 1.50, 0.14, 0.0, 1.5, 9.81, 9.81, 0, 1.0);
  assert.equal(flipped.flipped, true);
  assert.ok(flipped.y > 1.49);

  // Zero-G hides contact shadow
  const zeroG = computeContactShadowParams(0.4, 0.8, 0.14, 0.0, 1.5, 0.0, 0.0, 0, 1.0);
  assert.equal(zeroG.visible, false);
});

test("SurfaceBuffers computes honest compression/stretch area strain and wobble energy without moving vertices", () => {
  const sb = new SurfaceBuffers(8, 4);
  const tri = new Uint32Array([0, 1, 2]);
  const triMat = new Uint8Array([0]);
  const weld = new Uint32Array([0, 1, 2]);
  const restPos = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]);
  sb.rebuildIndices(tri, triMat, 1, 3, restPos);

  // Compressed triangle (0.6x area) -> negative strain
  const compPos = new Float32Array([0, 0, 0, 0.77, 0, 0, 0, 0.77, 0]);
  sb.updatePositionsAndNormals(compPos, weld, 3, 1 / 60, false);
  assert.ok(sb.vertStrain[0] < -0.35, `compressed triangle must have negative strain, got ${sb.vertStrain[0]}`);
  assert.ok(sb.vertStrain[1] > 0.2, `rapid strain change must raise wobble energy, got ${sb.vertStrain[1]}`);
  // Honesty check: weldedPos matches input positions exactly (unwelded identity)
  for (let i = 0; i < 9; i++) {
    assert.ok(Math.abs(sb.weldedPos[i] - compPos[i]) < 1e-6);
  }

  // Stretched triangle (1.8x area) -> positive strain
  const stretchPos = new Float32Array([0, 0, 0, 1.35, 0, 0, 0, 1.35, 0]);
  sb.updatePositionsAndNormals(stretchPos, weld, 3, 1 / 60, false);
  assert.ok(sb.vertStrain[0] > 0.4, `stretched triangle must have positive strain, got ${sb.vertStrain[0]}`);
});

test("Face anticipation braces before imminent floor/wall impact and blooms dazed recovery after heavy slam", () => {
  const ant = computeImpactAnticipation(
    [0.0, 0.42, 0.0],
    [0.0, -5.5, 0.0],
    [-1.2, 0.0, -0.8],
    [1.2, 1.5, 0.8],
    false,
    false,
    0.14
  );
  assert.ok(ant.level > 0.6, `fast drop toward floor should trigger anticipation, got ${ant.level}`);
  assert.equal(ant.ny, 1);

  // Grabbed body never triggers fall anticipation
  const antGrab = computeImpactAnticipation(
    [0.0, 0.42, 0.0],
    [0.0, -5.5, 0.0],
    [-1.2, 0.0, -0.8],
    [1.2, 1.5, 0.8],
    true,
    false,
    0.14
  );
  assert.equal(antGrab.level, 0);

  // Face controller: anticipation widens eyes & shrinks pupils, heavy impact flinches then blooms dazed spirals
  const ctrl = new BuddyFaceController(101);
  ctrl.setAnticipation(ant.level, ant.nx, ant.ny, ant.nz);
  for (let i = 0; i < 6; i++) {
    ctrl.update(1 / 60, { state: 0, flags: 0, tear_progress: 0, core_speed: 5.5 }, false, null, null, null, null, null);
  }
  assert.ok(ctrl.out.eyeOpen > 1.15 && ctrl.out.pupilScale < 0.72, "anticipation should widen eyes and shrink pupils");

  // Heavy slam arrives
  ctrl.handleEvent({ type: EVENT_TYPE.IMPACT, body: 0, magnitude: 10.5, param: 7.5 });
  for (let i = 0; i < 3; i++) {
    ctrl.update(1 / 60, { state: 0, flags: 0, tear_progress: 0, core_speed: 0 }, false, null, null, null, null, null);
  }
  assert.ok(ctrl.out.squintX > 0.55, `heavy slam should trigger immediate chevron wince, got ${ctrl.out.squintX}`);

  // 0.35 s later, flinch fades into dizzy spiral recovery tail
  for (let i = 0; i < 24; i++) {
    ctrl.update(1 / 60, { state: 0, flags: 0, tear_progress: 0, core_speed: 0 }, false, null, null, null, null, null);
  }
  assert.ok(ctrl.out.spiralMix > 0.35, `heavy slam should bloom dazed spiral recovery, got ${ctrl.out.spiralMix}`);
});

test("ImpactReplayBuffer captures heavy impact window and plays back interpolated 0.25x frames", () => {
  const rb = new ImpactReplayBuffer(32, 4, 2);
  const pos = new Float32Array(12);
  const anc = new Float32Array(6);

  for (let f = 0; f < 40; f++) {
    pos[0] = f * 0.01;
    anc[0] = f * 0.01;
    if (f === 18) rb.markHeavyImpact(0.85);
    rb.record(pos, 4, anc, 2, 1);
  }
  assert.equal(rb.hasClip, true, "heavy impact + 18 post frames should freeze a replay clip");
  assert.equal(rb.startPlayback(1, 4), true);

  const s0 = rb.samplePlayback(1 / 60, 1, 4);
  const s1 = rb.samplePlayback(1 / 60, 1, 4);
  assert.ok(s0 !== null && s1 !== null);
  assert.ok(s1.progress > s0.progress && s1.progress < 0.2, "0.25x playback should advance slowly");
  // Epoch mismatch cancels playback safely
  assert.equal(rb.samplePlayback(1 / 60, 2, 4), null);
  assert.equal(rb.playing, false);
});
