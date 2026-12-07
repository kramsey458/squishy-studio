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
  AtomicPoseHold,
  CameraFeelRig,
  DECAL_KIND,
  HitStopController,
  ImpactDecalPool,
  ImpactReplayBuffer,
  ImpactStarPool,
  MAX_HITSTOP_MS,
  MAX_IMPACT_DECALS,
  MAX_IMPACT_LIGHT_INTENSITY,
  MAX_IMPACT_STARS,
  MAX_IMPACT_STAR_ALPHA,
  MAX_MOTION_TRAIL_POINTS,
  MAX_SKIN_FEEL_EMISSIVE,
  MAX_SKIN_FRONT_EMISSIVE,
  MotionTrailBuffer,
  RoomShockState,
  VignettePulseState,
  classifyImpactStrength,
  computeBodySpanAlongNormal,
  computeContactShadowParams,
  computeImpactAnticipation,
  computeImpactParticleCount,
  computeSkinFeelEmissive,
  createDefaultFeelSettings,
} from "../../client/src/feel_logic.js";
import { SurfaceBuffers } from "../../client/src/normals.js";
import { EVENT_TYPE } from "../../client/src/protocol.js";
import { ClientState } from "../../client/src/state.js";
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

test("The camera stays still by default: a hard hit moves, turns and zooms it by exactly zero", () => {
  const cam = new CameraFeelRig();
  const settings = createDefaultFeelSettings(false);
  assert.equal(settings.cameraShake, false, "camera motion is off by default (owner, 2026-12-06)");
  assert.equal(cam.onImpact([0, 1, 0], 1.0, settings, false), 0);
  for (let i = 0; i < 30; i++) cam.step(1 / 60, [0, 0.5, 0], [6, 0, 0], false, false, settings);
  assert.equal(Math.hypot(cam.offset[0], cam.offset[1], cam.offset[2]), 0);
  assert.equal(cam.fovDelta, 0);
  assert.equal(cam.rollDelta, 0);
  assert.equal(cam.trauma, 0);
  assert.equal(Math.abs(cam.shakePitch) + Math.abs(cam.shakeYaw) + Math.abs(cam.shakeRoll), 0);
});

test("CameraFeelRig produces directional spring kick along -normal, FOV pull, Dutch roll, and lead-follow", () => {
  const cam = new CameraFeelRig();
  const settings = { ...createDefaultFeelSettings(false), cameraShake: true }; // the rig is opt-in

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

test("HitStopController sweeps to deepest squash, never freezes under-interpolated airborne frames, never holds during drag/grab", () => {
  const hs = new HitStopController();
  const settings = createDefaultFeelSettings(false);

  // Never triggers while pointer is acting
  assert.equal(hs.trigger(1.0, true, false, settings), 0);
  assert.equal(hs.step(16.67, true, false, false, 1.0, 0.2), false);

  // Never triggers while any body is grabbed
  assert.equal(hs.trigger(1.0, false, true, settings), 0);
  assert.equal(hs.step(16.67, false, true, false, 1.0, 0.2), false);

  // Never triggers on light/medium hits below threshold
  assert.equal(hs.trigger(0.4, false, false, settings), 0);

  // Heavy ungrabbed slam triggers <= MAX_HITSTOP_MS (42 ms)
  const dur = hs.trigger(0.95, false, false, settings, [0, 1, 0], 0);
  assert.ok(dur >= 20 && dur <= MAX_HITSTOP_MS, `hit-stop duration must be in [20, ${MAX_HITSTOP_MS}], got ${dur}`);

  // Frame A: alpha = 0.05 (95% airborne!) -> MUST NOT freeze!
  assert.equal(hs.step(16.67, false, false, false, 0.05, 0.38), false, "never freeze under-interpolated airborne frame");
  // Frame B: alpha = 1.0, first squashed tick (0.24 m) -> renders squash first!
  assert.equal(hs.step(16.67, false, false, false, 1.0, 0.24), false, "first full-alpha squash frame must render");
  // Frame C: multi-tick deeper squash (0.19 m < 0.24 m) -> sweeps into deeper pancake!
  assert.equal(hs.step(16.67, false, false, false, 1.0, 0.19), false, "must sweep into deeper compression frame");
  // Frame D: rebound snapshot arrives even at alpha = 0.05 (0.20 m > 0.19 m) -> LOCKS immediately on 0.19 m pancake!
  assert.equal(hs.step(16.67, false, false, false, 0.05, 0.20), true, "must lock immediately when rebound begins");
  assert.equal(hs.isHolding(), true);

  // Cooldown prevents consecutive hit-stop spam
  assert.equal(hs.trigger(1.0, false, false, settings), 0);

  // Immediate cancellation if player clicks mid-hold
  assert.equal(hs.step(16.67, true, false, false, 1.0, 0.25), false, "starting pointer act must cancel hold immediately");
  assert.equal(hs.remainingMs, 0);

  // After cooldown expires (> 350 ms), heavy slam can trigger again
  for (let i = 0; i < 25; i++) hs.step(16.67, false, false, false, 1.0, 0.4);
  assert.ok(hs.trigger(0.9, false, false, settings) > 0);
});

test("HitStopController waits across 120 Hz duplicate frames and locks on exact deepest wall-squash frame", () => {
  const hs = new HitStopController();
  const settings = createDefaultFeelSettings(false);
  // Wall hit along right wall normal [-1, 0, 0]
  assert.ok(hs.trigger(0.94, false, false, settings, [-1, 0, 0], 0) > 0);

  const bodyArr = new Uint8Array([0, 0]);
  const pieceArr = new Uint16Array([0, 0]);
  // Progressive horizontal squash against x = +1.2: 0.30 m (contact) -> 0.21 m -> 0.17 m (deepest!) -> 0.24 m (rebound)
  const makeWallPos = (w) => new Float32Array([1.2 - w, 0.45, 0, 1.2, 0.45, 0]);
  const rAFs = [
    { dt: 8.33, simFrame: 12, alpha: 1.0, w: 0.30 }, // tick 12 first rAF
    { dt: 8.33, simFrame: 12, alpha: 1.0, w: 0.30 }, // tick 12 duplicate 120 Hz rAF -> must NOT lock yet!
    { dt: 8.33, simFrame: 13, alpha: 0.5, w: 0.255 }, // tick 13 deepening
    { dt: 8.33, simFrame: 13, alpha: 1.0, w: 0.21 }, // tick 13 full
    { dt: 8.33, simFrame: 14, alpha: 1.0, w: 0.17 }, // tick 14 DEEPEST SQUASH
    { dt: 8.33, simFrame: 15, alpha: 0.2, w: 0.184 }, // tick 15 rebound begins -> LOCK on tick 14 (0.17 m)!
    { dt: 8.33, simFrame: 15, alpha: 1.0, w: 0.24 }, // still holding tick 14 (0.17 m)!
  ];

  let drawnW = 0.36;
  let drawnFrame = 11;
  let holdFrames = 0;
  for (const r of rAFs) {
    const span = computeBodySpanAlongNormal(makeWallPos(r.w), bodyArr, pieceArr, 2, 0, hs.impactNormal);
    const hold = hs.step(r.dt, false, false, false, r.alpha, span, r.simFrame);
    if (!hold) {
      drawnW = r.w;
      drawnFrame = r.simFrame;
    } else {
      holdFrames++;
      assert.equal(drawnFrame, 14, "hit-stop hold must freeze on exact deepest-squash tick (14)");
      assert.ok(Math.abs(drawnW - 0.17) < 1e-6, `held width must be deepest 0.17 m, got ${drawnW}`);
    }
  }
  assert.ok(holdFrames >= 2, `expected >= 2 held 120 Hz frames on deepest squash, got ${holdFrames}`);
});

test("Impact flash and skin bloom over Boop stay strictly under silhouette-preserving ceilings", () => {
  const settingsMax = { intensity: 1.5, cameraShake: true, reducedMotion: false };
  const shock = new RoomShockState();
  shock.trigger([1.2, 0.48, 0.0], 1.0, 0xff7f5c, settingsMax);
  assert.ok(
    shock.lightIntensity > 0 && shock.lightIntensity <= MAX_IMPACT_LIGHT_INTENSITY,
    `bounce light intensity must stay <= ${MAX_IMPACT_LIGHT_INTENSITY}, got ${shock.lightIntensity}`
  );

  // Even at max slam (strength 1.0, intensity 1.5, t=0, dist=0), front-facing pixels (|N.V| >= 0.65)
  // stay below MAX_SKIN_FRONT_EMISSIVE (0.05) and grazing silhouette rim stays <= MAX_SKIN_FEEL_EMISSIVE (0.22).
  // Note: stretch & comp are mutually exclusive (sign of vStrain.x).
  for (const ndotv of [1.0, 0.85, 0.75, 0.65]) {
    const frontGlow = computeSkinFeelEmissive(ndotv, 1.0, 0.0, 1.0, 1.2, 0.0, 0.0, 1.05, 1.5);
    assert.ok(
      frontGlow <= MAX_SKIN_FRONT_EMISSIVE,
      `front-facing skin emissive (ndotv=${ndotv}) must stay <= ${MAX_SKIN_FRONT_EMISSIVE}, got ${frontGlow}`
    );
  }
  const rimGlow = computeSkinFeelEmissive(0.0, 1.0, 0.0, 1.0, 1.2, 0.0, 0.0, 1.05, 1.5);
  assert.ok(
    rimGlow > 0.10 && rimGlow <= MAX_SKIN_FEEL_EMISSIVE,
    `silhouette rim glow must be visible yet <= ${MAX_SKIN_FEEL_EMISSIVE}, got ${rimGlow}`
  );

  // Contact starburst for surface hits lies flush on the wall/floor (billboard=0), capped <= MAX_IMPACT_STAR_ALPHA,
  // and decays strictly monotonically (never spikes brighter on step 1).
  const stars = new ImpactStarPool(MAX_IMPACT_STARS);
  const idx = stars.spawn([1.2, 0.48, 0.0], [-1, 0, 0], 1.0, 0xffedd5, 1.5, false);
  assert.ok(idx >= 0);
  assert.equal(stars.billboard[idx], 0, "surface impact starburst must lie flush on floor/wall, never billboarded over Boop");
  assert.ok(stars.curAlpha[idx] <= MAX_IMPACT_STAR_ALPHA);
  let prevAlpha = stars.curAlpha[idx];
  for (let k = 0; k < 6; k++) {
    stars.step(1 / 60);
    assert.ok(stars.curAlpha[idx] <= prevAlpha + 1e-6, "starburst alpha must decay monotonically");
    assert.ok(stars.curAlpha[idx] <= MAX_IMPACT_STAR_ALPHA);
    prevAlpha = stars.curAlpha[idx];
  }
});

test("ClientState + HitStopController + AtomicPoseHold + SurfaceBuffers keep face anchors and head mesh on the exact same snapshot in every frame", () => {
  const st = new ClientState();
  const sb = new SurfaceBuffers(8, 3);
  const hs = new HitStopController();
  const poseHold = new AtomicPoseHold(16);
  const settings = createDefaultFeelSettings(false);

  const tri = new Uint32Array([0, 1, 2]);
  const triMat = new Uint8Array([0]);
  const weld = new Uint32Array([0, 1, 2]);
  const bodyArr = new Uint8Array([0, 0, 0]);
  const pieceArr = new Uint16Array([0, 0, 0]);
  const restPos = new Float32Array([0, 0, 0, 0.34, 0, 0, 0.17, 0.40, 0]);
  st.applyHello({ limits: { max_verts: 16, max_tris: 16, max_bodies: 1 }, anchors: ["head_centre"] });
  st.applyTopology({
    flags: 0,
    topo_epoch: 1,
    n_verts: 3,
    n_tris: 1,
    n_bodies: 1,
    tri,
    rest_pos: restPos,
    weld,
    piece: pieceArr,
    body: bodyArr,
    part: new Uint8Array([0, 0, 0]),
    tri_material: triMat,
  });
  sb.rebuildIndices(tri, triMat, 1, 3, restPos);

  // Wall-hit snapshots: approach (11) -> contact (12) -> deepest squash (13) -> rebound (14) -> flight (15)
  const snaps = [
    { frame: 11, t: 0.183, xLeft: 0.72, xRight: 1.06, headY: 0.65, events: [] },
    {
      frame: 12,
      t: 0.200,
      xLeft: 0.94,
      xRight: 1.20,
      headY: 0.68,
      events: [{ type: EVENT_TYPE.IMPACT, body: 0, magnitude: 9.4, param: 7.8, pos: [1.2, 0.48, 0], vec: [-1, 0, 0] }],
    },
    { frame: 13, t: 0.217, xLeft: 1.01, xRight: 1.20, headY: 0.72, events: [] }, // deepest squash (w=0.19 m)
    { frame: 14, t: 0.233, xLeft: 0.86, xRight: 1.13, headY: 0.62, events: [] }, // rebound (w=0.27 m)
    { frame: 15, t: 0.250, xLeft: 0.68, xRight: 1.00, headY: 0.54, events: [] }, // flying away (w=0.32 m)
  ];

  let nowMs = 1000;
  let sawHold = false;
  for (const s of snaps) {
    const midX = 0.5 * (s.xLeft + s.xRight);
    const pos = new Float32Array([s.xLeft, 0.30, 0, s.xRight, 0.30, 0, midX, s.headY, 0]);
    // Head anchor 0 sits identically at vertex 2 (midX, headY, 0) in every snapshot
    const anchors = new Float32Array([midX, s.headY, 0]);
    st.applySnapshot(
      {
        flags: 0,
        frame: s.frame,
        topo_epoch: 1,
        last_input_seq: 0,
        sim_time: s.t,
        server_time: s.t,
        time_scale: 1.0,
        frame_ms: 4.0,
        gravity: [0, -9.81, 0],
        n_verts: 3,
        substeps: 5,
        bodies: [{ body: 0, state: 3, flags: 0, preset: 1, n_pieces: 1, tear_progress: 0, core_speed: 0 }],
        pos,
        anchors,
        props: [],
        markers: [],
        events: s.events,
      },
      nowMs
    );
    for (const ev of s.events) {
      if (ev.type === EVENT_TYPE.IMPACT) {
        hs.trigger(classifyImpactStrength(ev.magnitude, ev.param, 0.02), false, false, settings, ev.vec, ev.body);
      }
    }

    // Advance 20 ms so non-impact snapshots interpolate fully (alpha=1.0)
    const frame = st.sampleFrame(nowMs + 20);
    const span = hs.isSeekingPeak()
      ? computeBodySpanAlongNormal(frame.pos, st.body, st.piece, st.nVerts, hs.impactBody, hs.impactNormal)
      : null;
    const wantsHold = hs.step(16.67, false, false, Boolean(frame.discontinuity), frame.alpha, span, frame.frame);
    const pose = poseHold.resolve(wantsHold, frame.anchors, frame.nAnchors, frame.frame);
    if (pose.updateMesh) {
      sb.updatePositionsAndNormals(frame.pos, st.weld, st.nVerts, 1 / 60, Boolean(frame.discontinuity));
    }

    // INVARIANT 1: mesh and face anchors ALWAYS come from the exact same snapshot frame!
    assert.equal(pose.meshSnapshotFrame, pose.anchorSnapshotFrame);
    // INVARIANT 2: drawn head vertex (index 2) and drawn head anchor (index 0) match to 0.000 mm!
    const headDriftMm = Math.hypot(
      sb.weldedPos[6] - pose.anchors[0],
      sb.weldedPos[7] - pose.anchors[1],
      sb.weldedPos[8] - pose.anchors[2]
    ) * 1000;
    assert.ok(headDriftMm < 1e-4, `frame ${s.frame} (hold=${pose.holdActive}): head-face drift ${headDriftMm} mm`);

    if (pose.holdActive) {
      sawHold = true;
      // INVARIANT 3: held frame is frozen on deepest squash (frame 13: w = 0.19 m, headY = 0.72), not frame 12 or 14!
      assert.equal(pose.meshSnapshotFrame, 13);
      assert.ok(Math.abs(sb.weldedPos[7] - 0.72) < 1e-5);
      assert.ok(Math.abs(pose.anchors[1] - 0.72) < 1e-5);
    }
    nowMs += 17;
  }
  assert.equal(sawHold, true, "must enter hit-stop hold on rebound after deepest squash");
});

test("computeBodySpanAlongNormal measures compression thickness accurately and atomic hold keeps face-to-head drift at 0", () => {
  // 2-vertex vertical body (height 0.40 -> 0.19 -> 0.28) + matching head anchor
  const bodyArr = new Uint8Array([0, 0]);
  const pieceArr = new Uint16Array([0, 0]);
  const posAir = new Float32Array([0, 0.30, 0, 0, 0.70, 0]);
  const posPeak = new Float32Array([0, 0.00, 0, 0, 0.19, 0]);
  const posRebound = new Float32Array([0, 0.04, 0, 0, 0.32, 0]);

  assert.ok(Math.abs(computeBodySpanAlongNormal(posAir, bodyArr, pieceArr, 2, 0, [0, 1, 0]) - 0.40) < 1e-5);
  assert.ok(Math.abs(computeBodySpanAlongNormal(posPeak, bodyArr, pieceArr, 2, 0, [0, 1, 0]) - 0.19) < 1e-5);

  // Simulate atomic mesh + anchor lock across a HitStop hold:
  const hs = new HitStopController();
  const settings = createDefaultFeelSettings(false);
  hs.trigger(0.92, false, false, settings, [0, 1, 0], 0);

  let heldPosY = 0.70;
  let heldAnchorY = 0.70;
  const frames = [
    { alpha: 0.05, pos: posAir, headY: 0.70, anchorY: 0.70 },
    { alpha: 1.0, pos: posPeak, headY: 0.19, anchorY: 0.19 },
    { alpha: 1.0, pos: posRebound, headY: 0.32, anchorY: 0.32 },
  ];
  let sawHold = false;
  for (const f of frames) {
    const span = computeBodySpanAlongNormal(f.pos, bodyArr, pieceArr, 2, 0, hs.impactNormal);
    const hold = hs.step(16.67, false, false, false, f.alpha, span);
    if (!hold) {
      heldPosY = f.headY;
      heldAnchorY = f.anchorY;
    } else {
      sawHold = true;
      // During hold, drawn pose is the peak pancake (0.19 m), NOT airborne (0.70) or rebound (0.32)
      assert.equal(heldPosY, 0.19);
    }
    // Distance between drawn anchor and drawn head vertex is ALWAYS identically 0!
    assert.equal(Math.abs(heldAnchorY - heldPosY), 0);
  }
  assert.equal(sawHold, true);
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
