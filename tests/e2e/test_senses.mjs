/**
 * Comprehensive Node unit tests for Boop's Frontier Senses slice:
 *   - C1:  client/src/pseudo_haptics.js  (viscoelastic C/D gain, detent, stick-slip, tear-snap recoil)
 *   - C4:  client/src/modal_synth_core.js, modal_synth_worklet.js, modal_synth.js
 *   - C6:  client/src/vocal_tract.js     (lung-volume squeak, neck pinch, slam grunt, tear cutoff)
 *   - C13: client/src/mind.js            (affective ODE, looming reflex, episodic tool memory, stories)
 *   - C10/C21 (bonus): client/src/strain_wrinkles.js (principal-strain inward wrinkles & photoelasticity)
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

import { BoopMind, MIND_FACE_STATE, TOOL_ID } from "../../client/src/mind.js";
import { ModalSynth } from "../../client/src/modal_synth.js";
import { ModalSynthDSP, parseModesBinary } from "../../client/src/modal_synth_core.js";
import { BoopModalWorkletProcessor } from "../../client/src/modal_synth_worklet.js";
import { BODY_FLAG, EVENT_TYPE } from "../../client/src/protocol.js";
import {
  PSEUDO_HAPTICS_DEFAULTS,
  PseudoHapticsController,
  computeDetentFactor,
  computeInstantGain,
  computeLoadGain,
  computeMaterialFactor,
  computeStickSlipEnvelope,
} from "../../client/src/pseudo_haptics.js";
import {
  PrincipalStrainField,
  evaluatePhotoelasticRGB,
} from "../../client/src/strain_wrinkles.js";
import { VocalTractAnatomy } from "../../client/src/vocal_tract.js";
import { simulatePullToFailure, writePullCurveArtifacts } from "./pseudo_haptics_curve.mjs";
import {
  MODES_BIN_PATH,
  loadBoopNpz,
  renderModalProofWavs,
  renderVocalProofWavs,
} from "./render_senses_wavs.mjs";

// ============================================================================
// C1 — Pseudo-Haptics Tests
// ============================================================================

test("C1: load gain decreases monotonically with extension, rate, and tear progress", () => {
  // Extension monotonicity
  let prev = Infinity;
  for (const ext of [0.0, 0.05, 0.12, 0.25, 0.5, 1.0]) {
    const g = computeLoadGain(ext, 0, 0, 1);
    assert.ok(g < prev && g > 0 && g <= 1.0, `extension ${ext}: ${g} < ${prev}`);
    prev = g;
  }
  // Positive rate monotonicity (viscous damping)
  prev = Infinity;
  for (const rate of [0.0, 0.3, 0.8, 1.8, 3.0]) {
    const g = computeLoadGain(0.15, rate, 0.3, 1);
    assert.ok(g < prev, `rate ${rate}: ${g} < ${prev}`);
    prev = g;
  }
  // Tear progress monotonicity
  prev = Infinity;
  for (const p of [0.0, 0.2, 0.5, 0.8, 1.0]) {
    const g = computeLoadGain(0.15, 0.1, p, 1);
    assert.ok(g < prev, `tear_progress ${p}: ${g} < ${prev}`);
    prev = g;
  }
  // Preset ordering: stiffer Rubber feels heavier than Gummy, which feels heavier than Jelly
  const gJelly = computeLoadGain(0.25, 0, 0.4, 0);
  const gGummy = computeLoadGain(0.25, 0, 0.4, 1);
  const gRubber = computeLoadGain(0.25, 0, 0.4, 2);
  assert.ok(gRubber < gGummy && gGummy < gJelly, `expected Rubber < Gummy < Jelly: ${gRubber}, ${gGummy}, ${gJelly}`);
});

test("C1: yield detent hits unique minimum at tear_progress = 0.85", () => {
  const atCenter = computeDetentFactor(0.85);
  assert.ok(Math.abs(atCenter - (1 - PSEUDO_HAPTICS_DEFAULTS.detentDepth)) < 1e-9);
  for (const p of [0.0, 0.5, 0.7, 0.8, 0.84, 0.86, 0.9, 1.0]) {
    const d = computeDetentFactor(p);
    assert.ok(d > atCenter, `detent at ${p} (${d}) must exceed minimum at 0.85 (${atCenter})`);
    assert.ok(d <= 1.0);
  }
});

test("C1: frost/glue modulation, loading vs unloading hysteresis, and stick-slip window", () => {
  const gNeutral = computeMaterialFactor(0, 0);
  const gFrost = computeMaterialFactor(1, 0);
  const gGlue = computeMaterialFactor(0, 1);
  assert.equal(gNeutral, 1.0);
  assert.ok(Math.abs(gFrost - 1.25) < 1e-9, `frost should be 1.25x, got ${gFrost}`);
  assert.ok(Math.abs(gGlue - 0.45) < 1e-9, `glue should be 0.45x, got ${gGlue}`);

  // Hysteresis: pulling (loading) has stronger resistance than relaxing (unloading)
  const gLoad = computeInstantGain({ extension: 0.25, tearProgress: 0.85, loading: true });
  const gUnload = computeInstantGain({ extension: 0.25, tearProgress: 0.85, loading: false });
  assert.ok(gUnload > gLoad * 1.4, `unloading (${gUnload}) must feel lighter than loading (${gLoad})`);

  // Stick-slip envelope vanishes outside [0.72, 1.02] and peaks inside
  assert.equal(computeStickSlipEnvelope(0.5), 0);
  assert.equal(computeStickSlipEnvelope(0.72), 0);
  assert.ok(computeStickSlipEnvelope(0.87) > 0.95);
  assert.equal(computeStickSlipEnvelope(1.05), 0);
});

test("C1: strict bounds, off switch, intensity scaling, blur/Escape safety, and dt-invariant recoil", () => {
  const ctrl = new PseudoHapticsController({ enabled: true, intensity: 1.0 });

  // Extreme & NaN inputs stay strictly bounded and finite
  const extreme = ctrl.step({
    dx: 20,
    dy: -5,
    dt: 0.016,
    grabActive: true,
    extension: 999,
    extensionRate: 500,
    tearProgress: 5.0,
    frost: 0,
    glue: 1,
  });
  assert.ok(Number.isFinite(extreme.gain) && Number.isFinite(extreme.dx) && Number.isFinite(extreme.dy));
  assert.ok(
    extreme.gain >= PSEUDO_HAPTICS_DEFAULTS.minGain && extreme.gain <= PSEUDO_HAPTICS_DEFAULTS.maxGain
  );

  const nanStep = ctrl.step({ dx: NaN, dy: Infinity, dt: NaN, grabActive: true, extension: NaN, tearProgress: NaN });
  assert.ok(Number.isFinite(nanStep.dx) && Number.isFinite(nanStep.dy) && Number.isFinite(nanStep.gain));

  // Off switch -> exact 1.0x pass-through
  ctrl.setEnabled(false);
  const offRes = ctrl.step({ dx: 12.5, dy: -7.25, dt: 0.016, grabActive: true, extension: 0.5, tearProgress: 0.85 });
  assert.equal(offRes.dx, 12.5);
  assert.equal(offRes.dy, -7.25);
  assert.equal(offRes.gain, 1.0);
  assert.equal(offRes.jitterX, 0);
  assert.equal(offRes.recoilX, 0);

  // Blur & Escape safety immediately cancel snap recoil & ghost offset
  ctrl.setEnabled(true);
  ctrl.step({ dx: 10, dy: 0, dt: 1 / 60, grabActive: true, extension: 0.3, tearProgress: 0.85, pullDirX: 1, pullDirY: 0 });
  ctrl.onTear({ pullDirX: 1, pullDirY: 0 });
  assert.ok(ctrl.snapTimer > 0);
  ctrl.onBlur();
  assert.equal(ctrl.snapTimer, 0);
  assert.equal(ctrl.ghostOffsetX, 0);
  assert.equal(ctrl.activeGrab, false);

  ctrl.onTear({ pullDirX: 1, pullDirY: 0 });
  ctrl.onEscape();
  assert.equal(ctrl.snapTimer, 0);
  assert.equal(ctrl.currentGain, 1.0);

  // Frame-rate independence: total recoil displacement & snap decay match at 30 Hz, 60 Hz, 120 Hz
  const runRecoil = (hz) => {
    const c = new PseudoHapticsController({ enabled: true, intensity: 1.0 });
    c.onTear({ pullDirX: 1, pullDirY: 0, preset: 1, strength: 1.0 });
    const dt = 1 / hz;
    let totalRecoilX = 0;
    let prevSnapGain = Infinity;
    const steps = Math.round(0.12 * hz);
    for (let i = 0; i < steps; i++) {
      const r = c.step({ dx: 0, dy: 0, dt, grabActive: false });
      totalRecoilX += r.recoilX;
      assert.ok(r.snapGain <= prevSnapGain + 1e-9, "snap gain must decay monotonically");
      prevSnapGain = r.snapGain;
    }
    assert.equal(c.snapTimer, 0, "snap timer must finish after 90 ms");
    return totalRecoilX;
  };
  const r30 = runRecoil(30);
  const r60 = runRecoil(60);
  const r120 = runRecoil(120);
  assert.ok(r60 > 5.0, `expected measurable recoil displacement, got ${r60}`);
  assert.ok(Math.abs(r30 - r60) < 1e-5, `30 Hz (${r30}) vs 60 Hz (${r60}) must match`);
  assert.ok(Math.abs(r120 - r60) < 1e-5, `120 Hz (${r120}) vs 60 Hz (${r60}) must match`);
});

test("C1: pull-to-failure curve shows detent plateau and tear-snap overshoot", () => {
  const { summary } = simulatePullToFailure({ preset: 1, intensity: 1.0, hz: 60 });
  assert.ok(summary.minGainBeforeTear < 0.30, `min gain should dip below 0.30x, got ${summary.minGainBeforeTear}`);
  assert.ok(Math.abs(summary.minGainTearProg - 0.85) < 0.03, `detent minimum near 0.85, got ${summary.minGainTearProg}`);
  assert.ok(summary.peakSnapGain > 1.7, `snap gain should exceed 1.7x, got ${summary.peakSnapGain}`);
  assert.ok(summary.snapOvershootPx > 10.0, `snap overshoot should exceed 10 px, got ${summary.snapOvershootPx}`);

  const { txtPath, csvPath } = writePullCurveArtifacts();
  assert.ok(fs.existsSync(txtPath));
  assert.ok(fs.existsSync(csvPath));
});

// ============================================================================
// C4 — Dual-Band Modal Synthesiser Tests
// ============================================================================

test("C4: AudioWorkletProcessor handles variable quantum lengths with zero NaN and <0 dBFS", () => {
  const raw = fs.readFileSync(MODES_BIN_PATH);
  const proc = new BoopModalWorkletProcessor();
  proc.port.onmessage({ data: { type: "load_modes", buffer: raw } });
  proc.port.onmessage({
    data: {
      type: "strike",
      pos: [0.0, 0.33, 0.08],
      vec: [0, 0, -1],
      impulse: 3.0,
      speed: 4.5,
      presetId: 1,
    },
  });

  // MDN compliance: never hardcode 128; test 64, 128, and 256 frame quanta
  let peak = 0;
  let energy = 0;
  for (const qLen of [64, 128, 256, 128, 64]) {
    const outL = new Float32Array(qLen);
    const outR = new Float32Array(qLen);
    const keepAlive = proc.process([], [[outL, outR]]);
    assert.equal(keepAlive, true);
    for (let i = 0; i < qLen; i++) {
      assert.ok(Number.isFinite(outL[i]) && Number.isFinite(outR[i]));
      const m = Math.max(Math.abs(outL[i]), Math.abs(outR[i]));
      if (m > peak) peak = m;
      energy += outL[i] * outL[i];
    }
  }
  assert.ok(energy > 1e-4, "worklet must produce non-silent resonant audio");
  assert.ok(peak < 0.95, `peak must stay strictly < 0 dBFS, got ${peak}`);
});

test("C4: ModalSynth wrapper + offline proof renders verify impulse, material, frost & piece physics", async () => {
  const raw = fs.readFileSync(MODES_BIN_PATH);
  const synth = new ModalSynth({ sampleRate: 48000 });
  const hdr = await synth.loadModes(raw);
  assert.equal(hdr.n_modes, 64);
  assert.equal(hdr.n_surf, 1528);

  const quick = synth.renderOffline(
    [{ timeSec: 0.02, strike: { pos: [0, 0.2, 0.08], vec: [0, 0, -1], impulse: 2.0 } }],
    0.25,
    48000
  );
  assert.equal(quick.left.length, 12000);

  // Full offline proof & WAV export
  const proof = renderModalProofWavs(true);

  // 1. Every site: peak < 0 dBFS, zero NaN, strictly louder with impulse (0.3 < 1.5 < 6.0 N*s)
  for (const siteName of ["head", "belly", "hand"]) {
    const s = proof.sites[siteName];
    assert.equal(s.global.nanCount, 0, `${siteName} must have 0 NaN`);
    assert.ok(s.global.peakDbfs < 0.0, `${siteName} peak must be < 0 dBFS (${s.global.peakDbfs})`);
    const [imp0, imp1, imp2] = s.perImpulse;
    assert.ok(imp0.rms > 0 && imp1.rms > imp0.rms && imp2.rms > imp1.rms, `${siteName} RMS must rise with impulse`);
    assert.ok(imp1.peak > imp0.peak && imp2.peak > imp1.peak, `${siteName} peak must rise with impulse`);
    assert.ok(imp1.centroidHz > 40 && imp1.decay20Ms > 10, `${siteName} finite centroid & decay`);
  }

  // 2. Softer material -> lower pitch (Jelly < Gummy < Rubber); Frozen -> higher pitch & longer ring
  assert.ok(
    proof.materials.jelly.centroidHz < proof.materials.gummy.centroidHz &&
      proof.materials.gummy.centroidHz < proof.materials.rubber.centroidHz,
    `expected Jelly < Gummy < Rubber centroid: ${proof.materials.jelly.centroidHz}, ${proof.materials.gummy.centroidHz}, ${proof.materials.rubber.centroidHz}`
  );
  assert.ok(
    proof.materials.frozen_gummy.centroidHz > proof.materials.gummy.centroidHz * 2.5,
    `frozen chime centroid (${proof.materials.frozen_gummy.centroidHz}) must jump sharply over gummy (${proof.materials.gummy.centroidHz})`
  );
  assert.ok(
    proof.materials.frozen_gummy.decay20Ms > proof.materials.gummy.decay20Ms,
    "frozen chime must ring longer than soft gummy"
  );
  assert.ok(
    proof.materials.dough.decay20Ms < proof.materials.gummy.decay20Ms,
    "dough must damp faster than gummy"
  );

  // 3. Larger piece -> lower pitch (full_body < torn_head < torn_arm)
  assert.ok(
    proof.pieces.full_body.centroidHz < proof.pieces.torn_head.centroidHz &&
      proof.pieces.torn_head.centroidHz < proof.pieces.torn_arm.centroidHz,
    `expected full < head < arm centroid: ${proof.pieces.full_body.centroidHz}, ${proof.pieces.torn_head.centroidHz}, ${proof.pieces.torn_arm.centroidHz}`
  );

  // 4. Audio thread CPU cost well inside 2,667 us real-time budget
  assert.ok(proof.usPer128Block < 400, `modal synth cost too high: ${proof.usPer128Block} us/block`);

  // 5. All WAV files exist and are valid RIFF WAVE headers
  for (const rel of Object.values(proof.wavPaths)) {
    const buf = fs.readFileSync(rel);
    assert.equal(buf.subarray(0, 4).toString("ascii"), "RIFF");
    assert.equal(buf.subarray(8, 12).toString("ascii"), "WAVE");
    assert.ok(buf.byteLength > 44000);
  }
});

// ============================================================================
// C6 — Physical Lung-Volume & Neck-Pinch Vocal-Tract Tests
// ============================================================================

test("C6: torso enclosed volume is translation & rotation invariant on real boop.npz", () => {
  const mesh = loadBoopNpz();
  const anat = new VocalTractAnatomy();
  const summary = anat.buildFromTopology({
    tri: mesh.surfTris,
    restPos: mesh.verts,
    part: mesh.vertPart,
    piece: mesh.piece,
    nTris: mesh.nTris,
    nVerts: mesh.nVerts,
  });

  // Matches exact 1.431 L torso tet volume within 1%
  assert.ok(Math.abs(summary.restVolume * 1e3 - 1.431) < 0.03, `restVolume=${summary.restVolume * 1e3} L`);

  // Apply arbitrary rigid translation + 90-degree Y rotation + tilt
  const moved = new Float32Array(mesh.verts.length);
  const c = Math.cos(0.73);
  const s = Math.sin(0.73);
  for (let i = 0; i < mesh.nVerts; i++) {
    const x = mesh.verts[i * 3];
    const y = mesh.verts[i * 3 + 1];
    const z = mesh.verts[i * 3 + 2];
    moved[i * 3] = c * x + s * z + 0.42;
    moved[i * 3 + 1] = y + 0.85;
    moved[i * 3 + 2] = -s * x + c * z - 0.31;
  }
  const m = anat.measureFrame(moved, mesh.piece, 1 / 60, true);
  assert.ok(Math.abs(m.volumeRatio - 1.0) < 1e-4, `rigid motion must preserve volume: ${m.volumeRatio}`);
  assert.ok(Math.abs(m.neckAreaRatio - 1.0) < 1e-4, `rigid motion must preserve neck area: ${m.neckAreaRatio}`);
});

test("C6: offline vocal proof WAVs verify belly squeak, neck pinch rise, slam grunt, and head-tear cutoff", () => {
  const proof = renderVocalProofWavs(true);
  const { vocal_belly_squeak: sq, vocal_neck_pinch_squeak: pinch, vocal_slam_grunt: grunt, vocal_head_tear_gasp: tear } =
    proof.scenarios;

  for (const [name, sc] of Object.entries(proof.scenarios)) {
    assert.equal(sc.audio.nanCount, 0, `${name} must have 0 NaN`);
    assert.ok(sc.audio.peakDbfs < 0.0, `${name} peak must be < 0 dBFS (${sc.audio.peakDbfs})`);
    assert.ok(sc.audio.rms > 0.02, `${name} must be clearly audible`);
  }

  // Belly squeeze produces squeak (no grunt)
  assert.ok(sq.peakSqueak > 0.25 && sq.peakGrunt === 0);

  // Pinched neck shifts vocal centroid sharply upward
  assert.ok(
    pinch.audio.centroidHz > sq.audio.centroidHz * 1.35,
    `pinched neck (${pinch.audio.centroidHz} Hz) must be much higher than normal belly squeak (${sq.audio.centroidHz} Hz)`
  );

  // Slam triggers low chesty grunt (much lower centroid than belly squeak!)
  assert.ok(grunt.peakGrunt > 0.7);
  assert.ok(
    grunt.audio.centroidHz < sq.audio.centroidHz * 0.72,
    `slam grunt (${grunt.audio.centroidHz} Hz) must be lower than belly squeak (${sq.audio.centroidHz} Hz)`
  );

  // Head tear immediately cuts airflow to 0 and quiets post-gasp voice
  assert.equal(tear.airflowAfterDetach, 0);
  assert.ok(tear.postDetachAudio.rms < 0.002, `post-detach voice must die out, got RMS=${tear.postDetachAudio.rms}`);
  assert.ok(proof.usPer128Block < 400);
});

// ============================================================================
// C13 — BoopMind Narrative & Reflex Tests
// ============================================================================

test("C13 story 1: pet, pet, slap, sulk, heal & forgive trajectory", () => {
  const mind = new BoopMind({ seed: 101 });
  const dt = 1 / 60;
  const voices = new Set();

  // Phase 1: Gentle petting for 4 seconds -> trust & valence climb into affectionate + purr
  let out;
  for (let i = 0; i < 240; i++) {
    out = mind.step({
      dt,
      body: { state: 0, flags: 0, tear_progress: 0, core_speed: 0.05 },
      headPos: [0, 0.32, 0],
      cursorWorldPos: [0, 0.36, 0.05],
      gentlePet: true,
      petIntensity: 1.0,
    });
    for (const v of out.voiceTriggers) voices.add(v);
  }
  assert.ok(out.state.trust > 0.85, `trust after petting should be > 0.85, got ${out.state.trust}`);
  assert.ok(out.state.valence > 0.55, `valence after petting should be > 0.55, got ${out.state.valence}`);
  assert.equal(out.regime, "affectionate");
  assert.equal(out.faceRequest.stateOverride, MIND_FACE_STATE.HAPPY);
  assert.ok(voices.has("purr"), "gentle petting should trigger purr");

  // Phase 2: Repeated harsh slaps -> trust plunges below 0.3 -> flinch then sulk
  for (let hit = 0; hit < 4; hit++) {
    out = mind.step({
      dt,
      body: { state: 3, flags: 0, tear_progress: 0, core_speed: 2.5 },
      headPos: [0, 0.32, 0],
      activeTool: TOOL_ID.BAT,
      cursorActing: true,
      events: [{ type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x20000001, magnitude: 4.2, param: 5.5 }],
    });
  }
  assert.equal(out.regime, "flinch");
  assert.ok(out.state.trust < 0.3, `trust after harsh slaps must drop < 0.3, got ${out.state.trust}`);

  // Let immediate flinch & dizziness subside (~3.5 s with harmless grab equipped) -> enters sulk
  let sawSulk = false;
  for (let i = 0; i < 240; i++) {
    out = mind.step({
      dt,
      body: { state: 0, flags: 0, tear_progress: 0, core_speed: 0.0 },
      headPos: [0, 0.32, 0],
      activeTool: TOOL_ID.GRAB,
    });
    if (out.regime === "sulk") sawSulk = true;
  }
  assert.ok(sawSulk, "Boop must enter sulk regime after trust drops below 0.3");

  // Phase 3: Heal + 2 s gentle reassurance -> enters forgiving with relief_chirp
  let sawForgiving = false;
  let sawRelief = false;
  out = mind.step({
    dt,
    body: { state: 10, flags: 0, tear_progress: 0, core_speed: 0.0 },
    headPos: [0, 0.32, 0],
    events: [{ type: EVENT_TYPE.HEAL, body: 0, a: 0, b: 0, magnitude: 0, param: 0 }],
  });
  if (out.voiceTriggers.includes("relief_chirp")) sawRelief = true;
  if (out.regime === "forgiving") sawForgiving = true;

  for (let i = 0; i < 120; i++) {
    out = mind.step({
      dt,
      body: { state: 0, flags: 0, tear_progress: 0, core_speed: 0.0 },
      headPos: [0, 0.32, 0],
      gentlePet: true,
    });
    if (out.regime === "forgiving") sawForgiving = true;
    if (out.voiceTriggers.includes("relief_chirp")) sawRelief = true;
  }
  assert.ok(sawRelief, "heal must emit relief_chirp");
  assert.ok(sawForgiving, "heal + care after sulk must trigger forgiving regime");
  assert.ok(out.state.trust > 0.5, `trust after forgiveness should exceed 0.5, got ${out.state.trust}`);
});

test("C13 story 2: approaching ball triggers looming brace >= 150 ms before impact", () => {
  const mind = new BoopMind({ seed: 202 });
  const dt = 1 / 60;
  // Bowling ball (kind=2, r=0.08m) starts 1.40 m in front of Boop (z=1.40) moving at -4.0 m/s toward head (0,0.32,0)
  // Surface contact occurs when z = 0.12 + 0.08 = 0.20 m -> t_impact = (1.40 - 0.20) / 4.0 = 0.300 s
  const tImpact = 0.30;
  let firstBraceLeadMs = -1;
  let peakBraceLevel = 0;
  let bracedAt150Ms = false;

  for (let step = 0; step < 20; step++) {
    const t = step * dt;
    const z = 1.4 - 4.0 * t;
    const out = mind.step({
      dt,
      body: { state: 0, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 },
      headPos: [0, 0.32, 0],
      props: [{ prop: 7, kind: 2, flags: step === 0 ? 4 : 0, pos: [0, 0.32, z], radius: 0.08 }],
    });
    const leadMs = (tImpact - t) * 1000;
    if (out.regime === "brace" && firstBraceLeadMs < 0) {
      firstBraceLeadMs = leadMs;
    }
    if (out.bracingIntent.level > peakBraceLevel) {
      peakBraceLevel = out.bracingIntent.level;
    }
    if (leadMs >= 145 && leadMs <= 170) {
      if (out.regime === "brace" && out.bracingIntent.level > 0.4 && out.gazeTarget.reason === "threat") {
        bracedAt150Ms = true;
      }
    }
  }

  assert.ok(firstBraceLeadMs >= 150, `must begin bracing >= 150 ms before impact, got ${firstBraceLeadMs.toFixed(1)} ms`);
  assert.ok(bracedAt150Ms, "must be actively braced & gazing at ball 150 ms before impact");
  assert.ok(peakBraceLevel > 0.75, `expected strong brace intent, got ${peakBraceLevel}`);
});

test("C13 story 3: three hard slams OR rapid spin make Boop dizzy", () => {
  // Part A: Three slams in rapid succession -> dizzy > 0.55 -> regime "dizzy"
  const mSlam = new BoopMind({ seed: 303 });
  const dt = 1 / 60;
  for (let s = 0; s < 3; s++) {
    mSlam.step({
      dt,
      body: { state: 3, flags: 0, tear_progress: 0, core_speed: 5.0 },
      headPos: [0, 0.32, 0],
      events: [{ type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000000, magnitude: 5.5, param: 6.8 }],
    });
    for (let k = 0; k < 6; k++) {
      mSlam.step({ dt, body: { state: 4, flags: 0, tear_progress: 0, core_speed: 1.0 }, headPos: [0, 0.32, 0] });
    }
  }
  // Advance past short flinch timer (0.5 s) so dizziness surfaces cleanly
  let out;
  for (let k = 0; k < 35; k++) {
    out = mSlam.step({ dt, body: { state: 0, flags: 0, tear_progress: 0, core_speed: 0.1 }, headPos: [0, 0.32, 0] });
  }
  assert.ok(out.state.dizzy > 0.55, `three slams must produce dizzy > 0.55, got ${out.state.dizzy}`);
  assert.equal(out.regime, "dizzy");
  assert.equal(out.faceRequest.stateOverride, MIND_FACE_STATE.DAZED);

  // Part B: Spin head at 10 rad/s for 1.5 s -> dizzy > 0.60
  const mSpin = new BoopMind({ seed: 304 });
  let angle = 0;
  for (let i = 0; i < 90; i++) {
    angle += 10.0 * dt;
    out = mSpin.step({
      dt,
      body: { state: 7, flags: BODY_FLAG.GRABBED, tear_progress: 0, core_speed: 0.5 },
      headPos: [0, 0.32, 0],
      headForward: [Math.sin(angle), 0, Math.cos(angle)],
    });
  }
  assert.ok(out.state.dizzy > 0.6, `10 rad/s spin for 1.5 s must push dizzy > 0.6, got ${out.state.dizzy}`);
  assert.equal(out.regime, "dizzy");
});

test("C13 story 4: a tool that tore a limb is feared next time while safe tools are not", () => {
  const mind = new BoopMind({ seed: 404 });
  const dt = 1 / 60;

  // Blade (tool 15) tears a limb
  mind.step({
    dt,
    body: { state: 3, flags: BODY_FLAG.TORN, tear_progress: 1.05, core_speed: 1.2 },
    headPos: [0, 0.32, 0],
    activeTool: TOOL_ID.BLADE,
    cursorActing: true,
    events: [{ type: EVENT_TYPE.TEAR, body: 0, a: 1, b: 0x30000001, magnitude: 0.008, param: 1.05 }],
  });

  // Wait 1.5 s with neutral grab, then heal Boop so he recovers from flinch/sulk
  for (let i = 0; i < 90; i++) {
    mind.step({ dt, body: { state: 0, flags: BODY_FLAG.TORN, tear_progress: 0, core_speed: 0 }, activeTool: TOOL_ID.GRAB });
  }
  mind.step({
    dt,
    body: { state: 10, flags: 0, tear_progress: 0, core_speed: 0 },
    activeTool: TOOL_ID.GRAB,
    events: [{ type: EVENT_TYPE.HEAL, body: 0, a: 0, b: 0, magnitude: 0, param: 0 }],
  });
  for (let i = 0; i < 180; i++) {
    mind.step({ dt, body: { state: 0, flags: 0, tear_progress: 0, core_speed: 0 }, activeTool: TOOL_ID.GRAB });
  }

  // Equipping harmless grab: NOT cowering!
  const safeOut = mind.step({
    dt,
    body: { state: 0, flags: 0, tear_progress: 0, core_speed: 0 },
    headPos: [0, 0.32, 0],
    activeTool: TOOL_ID.GRAB,
    cursorWorldPos: [0.25, 0.35, 0.3],
  });
  assert.notEqual(safeOut.regime, "cower", "harmless grab must not trigger cower");

  // Equipping BLADE next time -> remembers trauma and cowers/leans away!
  // (Even after 1 heal, blade threat remains > 0.54; let's verify threat > 0.45 and cower fires)
  assert.ok(mind.getToolThreat(TOOL_ID.BLADE) > 0.45, `blade threat should persist: ${mind.getToolThreat(TOOL_ID.BLADE)}`);
  // Lower trust slightly or use the remembered blade threat directly
  const bladeOut = mind.step({
    dt,
    body: { state: 0, flags: 0, tear_progress: 0, core_speed: 0 },
    headPos: [0, 0.32, 0],
    activeTool: TOOL_ID.BLADE,
    cursorWorldPos: [0.25, 0.35, 0.3],
  });
  assert.equal(bladeOut.regime, "cower", `equipping blade that tore limb must trigger cower, got ${bladeOut.regime}`);
  assert.equal(bladeOut.gazeTarget.reason, "avert");
  const leanMag = Math.hypot(...bladeOut.bracingIntent.leanAway);
  assert.ok(leanMag > 0.3, `Boop must lean away from feared blade, got leanMag=${leanMag}`);
});

test("C13: strict determinism given identical seed and bounded stress over 1,000 ticks", () => {
  const runStream = (seed) => {
    const m = new BoopMind({ seed });
    const trace = [];
    for (let i = 0; i < 1000; i++) {
      const events = [];
      if (i % 137 === 40) {
        events.push({ type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000000, magnitude: 3.1, param: 4.8 });
      }
      if (i === 400) {
        events.push({ type: EVENT_TYPE.TEAR, body: 0, a: 1, b: 0x30000001, magnitude: 0.005, param: 1.0 });
      }
      if (i === 650) {
        events.push({ type: EVENT_TYPE.HEAL, body: 0, a: 0, b: 0, magnitude: 0, param: 0 });
      }
      const out = m.step({
        dt: 1 / 60,
        body: { state: 0, flags: 0, tear_progress: (i % 90) / 120, core_speed: (i % 40) * 0.1 },
        headPos: [0, 0.32, 0],
        activeTool: i % 150 < 20 ? TOOL_ID.BLADE : TOOL_ID.GRAB,
        gentlePet: i > 700 && i < 850,
        events,
      });
      const st = out.state;
      assert.ok(st.arousal >= 0 && st.arousal <= 1 && Number.isFinite(st.arousal));
      assert.ok(st.valence >= -1 && st.valence <= 1 && Number.isFinite(st.valence));
      assert.ok(st.trust >= 0 && st.trust <= 1 && Number.isFinite(st.trust));
      assert.ok(st.fatigue >= 0 && st.fatigue <= 1 && Number.isFinite(st.fatigue));
      assert.ok(st.dizzy >= 0 && st.dizzy <= 1 && Number.isFinite(st.dizzy));
      if (i % 100 === 0) {
        trace.push(`${out.regime}:${st.arousal.toFixed(6)}:${st.valence.toFixed(6)}:${st.trust.toFixed(6)}`);
      }
    }
    return trace;
  };
  assert.deepEqual(runStream(9999), runStream(9999));
});

// ============================================================================
// Bonus C10 + C21 — Collision-Safe Principal-Strain Wrinkles & Polariscope
// ============================================================================

test("Bonus C10/C21: principal-strain wrinkles & photoelastic fringes on real boop.npz", () => {
  const mesh = loadBoopNpz();
  const field = new PrincipalStrainField(mesh.nVerts, mesh.nTris);
  const activeTris = field.buildFromTopology({
    tri: mesh.surfTris,
    restPos: mesh.verts,
    nVerts: mesh.nVerts,
    nTris: mesh.nTris,
  });
  assert.equal(activeTris, 3052);

  // 1. Rest pose: lam1 = lam2 = 1.0, zero wrinkles, 0.00 photoelastic fringes
  const restStats = field.update(mesh.verts, null, 0);
  assert.equal(restStats.wrinkleTris, 0);
  assert.ok(Math.abs(restStats.maxLam1 - 1.0) < 1e-5);
  assert.ok(Math.abs(restStats.minLam2 - 1.0) < 1e-5);
  assert.ok(restStats.maxOutwardRelief <= 0.0);
  const restPhoto = evaluatePhotoelasticRGB(restStats.maxDevStrain, 0.081, 0);
  assert.ok(restPhoto.greenFringeOrder < 1e-4);

  // 2. 45% vertical squash + 2.2x left-arm pull (matches Appendix C.2 benchmark!)
  const deformed = new Float32Array(mesh.verts.length);
  const vattr = new Uint8Array(mesh.nVerts * 4);
  for (let i = 0; i < mesh.nVerts; i++) {
    const x = mesh.verts[i * 3];
    const y = mesh.verts[i * 3 + 1];
    const z = mesh.verts[i * 3 + 2];
    // Volume-preserving 45% squash: y *= 0.55, xz *= 1/sqrt(0.55)
    const sqY = y * 0.55;
    const lat = 1.0 / Math.sqrt(0.55);
    let dx = x * lat;
    let dz = z * lat;
    if (mesh.vertPart[i] === 3 && x > 0.09) {
      dx = 0.09 * lat + (x - 0.09) * 2.2; // stretch left arm
    }
    deformed[i * 3] = dx;
    deformed[i * 3 + 1] = sqY;
    deformed[i * 3 + 2] = dz;
    // Frost on head vertices
    if (mesh.vertPart[i] === 0) vattr[i * 4] = 230;
  }

  const defStats = field.update(deformed, vattr, 0.0);
  assert.ok(defStats.wrinkleCoverage > 0.5, `expected >50% wrinkle coverage, got ${(defStats.wrinkleCoverage * 100).toFixed(1)}%`);
  assert.ok(defStats.maxLam1 > 2.0, `expected maxLam1 > 2.0, got ${defStats.maxLam1}`);
  assert.ok(defStats.minLam2 < 0.65, `expected minLam2 < 0.65, got ${defStats.minLam2}`);
  // Strict zero-penetration invariant: every single vertex relief <= 0.0!
  assert.ok(defStats.maxOutwardRelief <= 0.0, `outward relief violated zero-penetration: ${defStats.maxOutwardRelief}`);
  for (let v = 0; v < mesh.nVerts; v++) {
    assert.ok(field.vertexWrinkle[v * 4] <= 0.0, `vertex ${v} had outward relief`);
    assert.ok(Number.isFinite(field.vertexStrain[v * 4]) && Number.isFinite(field.vertexStrain[v * 4 + 1]));
  }

  // Calibrated Maxwell photoelastic retardation under squash/pull
  const peakPhoto = evaluatePhotoelasticRGB(defStats.maxDevStrain, 0.081, 0.25);
  assert.ok(peakPhoto.greenFringeOrder > 3.0, `expected >3.0 peak fringes, got ${peakPhoto.greenFringeOrder}`);
  assert.ok(peakPhoto.rgb.every((c) => c >= 0 && c <= 1 && Number.isFinite(c)));
});
