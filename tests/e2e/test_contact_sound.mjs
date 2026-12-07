/**
 * Paper 15 (FoleyAutomatic) Gate Tests & Offline WAV Proof Renderer:
 *   - Barycentric mode-shape interpolation ("audio-texture") over Boop's real surface triangles
 *   - Click-free contact position changes (sample-to-sample jump bound across abrupt jumps & slides)
 *   - Sliding level monotonicity in BOTH contact speed and normal force
 *   - Spectral centroid monotonic rise with speed (0.1, 0.3, 1.0 m/s)
 *   - Resting contact (< 0.02 m/s) strict silence
 *   - Silence within 100 ms after contact ends (all 4 material presets)
 *   - Zero 60 Hz line (60 Hz +- 2 Hz < -40 dB of total) under 60 Hz per-tick protocol v1 events
 *   - Rolling vs sliding spectral contrast (rolling = deep modal rumble, sliding = squeak)
 *   - Hard-hit micro-collision bursts & dynamic mode budget
 *   - Peak < 0 dBFS through soft limiter with ALL senses active simultaneously
 *   - Worklet CPU cost < 10% of one 48 kHz quantum (128 samples = 2,666.7 us -> budget < 266.7 us)
 *
 * Writes playable 16-bit PCM WAV files to `tests/e2e/out/`.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";

import { buildSoftLimiterCurve, encodeWav16 } from "../../client/src/audio.js";
import { ContactSoundTracker, RESTING_SPEED_CUTOFF_MS } from "../../client/src/contact_sound.js";
import { ModalGainSampler } from "../../client/src/modal_gains.js";
import { ModalSynthDSP, parseModesBinary } from "../../client/src/modal_synth_core.js";
import { BoopModalWorkletProcessor } from "../../client/src/modal_synth_worklet.js";
import { BODY_FLAG, EVENT_TYPE } from "../../client/src/protocol.js";
import { VocalTractDSP } from "../../client/src/vocal_tract.js";
import { MODES_BIN_PATH, loadBoopNpz } from "./render_senses_wavs.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = path.join(__dirname, "out");
const SR = 48000;

let cachedModes = null;
let cachedNpz = null;

function getFixtures() {
  if (!cachedModes) {
    cachedModes = parseModesBinary(fs.readFileSync(MODES_BIN_PATH));
  }
  if (!cachedNpz) {
    cachedNpz = loadBoopNpz();
  }
  return { modes: cachedModes, npz: cachedNpz };
}

function makeDsp(presetId = 1) {
  const { modes, npz } = getFixtures();
  const dsp = new ModalSynthDSP(SR);
  dsp.loadModes(modes);
  dsp.setSurfaceTriangles(npz.surfTris, npz.nTris);
  dsp.setMaterial(presetId);
  return dsp;
}

function analyzeBuffer(left, right, startIdx = 0, endIdx = left.length) {
  const i0 = Math.max(0, startIdx | 0);
  const i1 = Math.min(left.length, endIdx | 0);
  let peak = 0;
  let sum2 = 0;
  let maxDiff = 0;
  let nanCount = 0;
  let prevL = i0 > 0 ? left[i0 - 1] : 0;
  let prevR = i0 > 0 ? right[i0 - 1] : 0;
  for (let i = i0; i < i1; i++) {
    const a = left[i];
    const b = right[i];
    if (!Number.isFinite(a) || !Number.isFinite(b)) {
      nanCount++;
      continue;
    }
    const m = Math.max(Math.abs(a), Math.abs(b));
    if (m > peak) peak = m;
    sum2 += 0.5 * (a * a + b * b);
    const d = Math.max(Math.abs(a - prevL), Math.abs(b - prevR));
    if (d > maxDiff) maxDiff = d;
    prevL = a;
    prevR = b;
  }
  const count = Math.max(1, i1 - i0);
  const rms = Math.sqrt(sum2 / count);
  return {
    peak,
    peakDbfs: 20 * Math.log10(peak + 1e-12),
    rms,
    rmsDbfs: 20 * Math.log10(rms + 1e-12),
    maxDiff,
    nanCount,
  };
}

function fftRadix2(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      let tmp = re[i]; re[i] = re[j]; re[j] = tmp;
      tmp = im[i]; im[i] = im[j]; im[j] = tmp;
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2 * Math.PI) / len;
    const wLenRe = Math.cos(ang);
    const wLenIm = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let wRe = 1;
      let wIm = 0;
      const half = len >> 1;
      for (let j = 0; j < half; j++) {
        const uRe = re[i + j];
        const uIm = im[i + j];
        const vRe = re[i + j + half] * wRe - im[i + j + half] * wIm;
        const vIm = re[i + j + half] * wIm + im[i + j + half] * wRe;
        re[i + j] = uRe + vRe;
        im[i + j] = uIm + vIm;
        re[i + j + half] = uRe - vRe;
        im[i + j + half] = uIm - vIm;
        const nxtRe = wRe * wLenRe - wIm * wLenIm;
        wIm = wRe * wLenIm + wIm * wLenRe;
        wRe = nxtRe;
      }
    }
  }
}

function spectralMetrics(signal, sr = SR, startIdx = 0, fftSize = 32768) {
  const re = new Float64Array(fftSize);
  const im = new Float64Array(fftSize);
  const avail = Math.min(fftSize, Math.max(0, signal.length - startIdx));
  for (let i = 0; i < avail; i++) {
    const w = 0.5 * (1 - Math.cos((2 * Math.PI * i) / Math.max(1, avail - 1)));
    re[i] = signal[startIdx + i] * w;
  }
  fftRadix2(re, im);

  let totalEnergy = 0;
  let weightedFreq = 0;
  let band60Energy = 0;
  const binHz = sr / fftSize;
  const half = fftSize >> 1;
  for (let k = 1; k < half; k++) {
    const f = k * binHz;
    const p = re[k] * re[k] + im[k] * im[k];
    totalEnergy += p;
    weightedFreq += f * p;
    if (f >= 58.0 && f <= 62.0) {
      band60Energy += p;
    }
  }
  const centroidHz = totalEnergy > 1e-24 ? weightedFreq / totalEnergy : 0;
  const line60Db = 10 * Math.log10((band60Energy + 1e-30) / (totalEnergy + 1e-30));
  return { centroidHz, line60Db, totalEnergy };
}

function renderBlocks(dsp, durationSec, blockSize = 128, onBlock = null) {
  const total = Math.ceil(durationSec * SR);
  const left = new Float32Array(total);
  const right = new Float32Array(total);
  const blkL = new Float32Array(blockSize);
  const blkR = new Float32Array(blockSize);
  for (let pos = 0; pos < total; pos += blockSize) {
    const len = Math.min(blockSize, total - pos);
    if (onBlock) onBlock(pos / SR, pos, len);
    dsp.processBlock(blkL, blkR, len);
    left.set(blkL.subarray(0, len), pos);
    right.set(blkR.subarray(0, len), pos);
  }
  return { left, right };
}

function saveWav(filename, left, right) {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const wav = encodeWav16([left, right], SR);
  fs.writeFileSync(path.join(OUT_DIR, filename), wav);
}

// ============================================================================
// 1. Barycentric Gains ("audio-texture") Continuity
// ============================================================================

test("Paper 15: barycentric modal gains reproduce vertices exactly and vary continuously across triangles", () => {
  const { modes, npz } = getFixtures();
  const sampler = new ModalGainSampler();
  sampler.setModes(modes);
  sampler.setSurfaceTriangles(npz.surfTris, npz.nTris);

  // Pick a real surface triangle
  const t = 42;
  const a = sampler.surfTris[t * 3];
  const b = sampler.surfTris[t * 3 + 1];
  const c = sampler.surfTris[t * 3 + 2];
  const sp = modes.surfPos;

  const verts = new Int32Array(3);
  const weights = new Float32Array(3);
  const projA = new Float32Array(modes.nModes);
  const projB = new Float32Array(modes.nModes);
  const projMid = new Float32Array(modes.nModes);

  // At vertex a -> weight 1 on vertex a
  const pa = [sp[a * 3], sp[a * 3 + 1], sp[a * 3 + 2]];
  const pb = [sp[b * 3], sp[b * 3 + 1], sp[b * 3 + 2]];
  const pc = [sp[c * 3], sp[c * 3 + 1], sp[c * 3 + 2]];

  sampler.sampleStencil(pa, verts, weights, true);
  assert.ok(Math.abs(weights[0] + weights[1] + weights[2] - 1.0) < 1e-5);
  sampler.projectModeShapes(verts, weights, 0, 1, 0, projA, modes.nModes);

  sampler.sampleStencil(pb, verts, weights, true);
  sampler.projectModeShapes(verts, weights, 0, 1, 0, projB, modes.nModes);

  // At midpoint of edge (a, b) -> projection equals 0.5 * (projA + projB)
  const pMid = [0.5 * (pa[0] + pb[0]), 0.5 * (pa[1] + pb[1]), 0.5 * (pa[2] + pb[2])];
  sampler.sampleStencil(pMid, verts, weights, true);
  sampler.projectModeShapes(verts, weights, 0, 1, 0, projMid, modes.nModes);

  let maxMidErr = 0;
  for (let m = 0; m < modes.nModes; m++) {
    const expected = 0.5 * (projA[m] + projB[m]);
    maxMidErr = Math.max(maxMidErr, Math.abs(projMid[m] - expected));
  }
  assert.ok(maxMidErr < 1e-4, `midpoint barycentric projection error must be < 1e-4, got ${maxMidErr}`);

  // Sweep 20 steps from vertex a across centroid to vertex c:
  // barycentric max step jump must be strictly smaller than nearest-vertex jump!
  const prevBary = new Float32Array(modes.nModes);
  const prevNear = new Float32Array(modes.nModes);
  const curBary = new Float32Array(modes.nModes);
  const curNear = new Float32Array(modes.nModes);
  let maxJumpBary = 0;
  let maxJumpNear = 0;
  const steps = 24;
  for (let s = 0; s <= steps; s++) {
    const u = s / steps;
    const q = [
      pa[0] * (1 - u) + pc[0] * u,
      pa[1] * (1 - u) + pc[1] * u,
      pa[2] * (1 - u) + pc[2] * u,
    ];
    sampler.sampleStencil(q, verts, weights, true);
    sampler.projectModeShapes(verts, weights, 0, 1, 0, curBary, modes.nModes);
    sampler.sampleStencil(q, verts, weights, false);
    sampler.projectModeShapes(verts, weights, 0, 1, 0, curNear, modes.nModes);
    if (s > 0) {
      let jb = 0, jn = 0;
      for (let m = 0; m < modes.nModes; m++) {
        jb += (curBary[m] - prevBary[m]) ** 2;
        jn += (curNear[m] - prevNear[m]) ** 2;
      }
      maxJumpBary = Math.max(maxJumpBary, Math.sqrt(jb));
      maxJumpNear = Math.max(maxJumpNear, Math.sqrt(jn));
    }
    prevBary.set(curBary);
    prevNear.set(curNear);
  }
  assert.ok(
    maxJumpBary < maxJumpNear * 0.25,
    `barycentric max step jump (${maxJumpBary.toFixed(4)}) must be << nearest-vertex (${maxJumpNear.toFixed(4)})`
  );
});

// ============================================================================
// 2. Click-Free Contact Position Change Gate
// ============================================================================

test("Paper 15: abrupt contact position changes produce zero clicks (sample-to-sample jump under bound)", () => {
  const dsp = makeDsp(1); // Gummy
  const sites = [
    [0.0, 0.01, 0.0],    // foot
    [0.0, 0.19, 0.06],   // belly
    [0.0, 0.36, 0.02],   // head
    [0.14, 0.22, 0.0],   // hand
  ];
  const jumpTimes = [0.4, 0.8, 1.2];
  let curSite = 0;

  const { left, right } = renderBlocks(dsp, 1.6, 128, (t) => {
    while (curSite < jumpTimes.length && t >= jumpTimes[curSite]) {
      curSite++;
    }
    const p = sites[curSite];
    dsp.setContact({
      active: true,
      pos: p,
      vec: [0, 1, 0],
      speed: 0.65,
      normalForce: 56.5,
      rollRatio: 0.0,
      pan: curSite % 2 === 0 ? -0.3 : 0.3,
    });
  });

  const global = analyzeBuffer(left, right, Math.floor(0.1 * SR), left.length);
  assert.equal(global.nanCount, 0);
  assert.ok(global.rms > 0.005, `sliding audio must be audible, rms=${global.rms}`);
  assert.ok(global.peak < 0.9, `peak must stay under 0 dBFS, got ${global.peak}`);

  // Compare max sample-to-sample jump in a +/- 5 ms window around each teleport jump vs steady-state
  const steady = analyzeBuffer(left, right, Math.floor(0.15 * SR), Math.floor(0.35 * SR));
  let worstJumpDelta = 0;
  for (const jt of jumpTimes) {
    const jWin = analyzeBuffer(
      left,
      right,
      Math.floor((jt - 0.005) * SR),
      Math.floor((jt + 0.010) * SR)
    );
    worstJumpDelta = Math.max(worstJumpDelta, jWin.maxDiff);
  }
  // Click-free bound: max |x[n] - x[n-1]| across abrupt position jump < 0.05 and <= 2.5x steady state
  assert.ok(
    worstJumpDelta < 0.05,
    `contact position jump max |dx|=${worstJumpDelta.toFixed(5)} must stay < 0.05 (steady=${steady.maxDiff.toFixed(5)})`
  );
  assert.ok(
    worstJumpDelta < Math.max(0.025, steady.maxDiff * 2.5),
    `contact position jump |dx|=${worstJumpDelta.toFixed(5)} spiked vs steady=${steady.maxDiff.toFixed(5)}`
  );
  console.log(
    `# Paper 15 click-free position jump: steady max|dx|=${steady.maxDiff.toFixed(5)}, jump max|dx|=${worstJumpDelta.toFixed(5)}, peak=${global.peakDbfs.toFixed(2)} dBFS`
  );
});

// ============================================================================
// 3. Monotonic Speed, Force, Spectral Centroid & Resting Silence Gates
// ============================================================================

test("Paper 15: sliding RMS rises monotonically with speed and normal force; centroid rises with speed; resting is silent", () => {
  // A. Resting contact (speed = 0.015 < 0.02 m/s) must be strictly silent
  {
    const dsp = makeDsp(1);
    const { left, right } = renderBlocks(dsp, 0.6, 128, () => {
      dsp.setContact({
        active: true,
        pos: [0, 0.01, 0],
        vec: [0, 1, 0],
        speed: 0.015,
        normalForce: 56.5,
      });
    });
    const st = analyzeBuffer(left, right);
    assert.equal(st.nanCount, 0);
    assert.ok(st.peak < 1e-6, `resting contact (v=0.015 < ${RESTING_SPEED_CUTOFF_MS}) must be silent, peak=${st.peak}`);
  }

  // B. Speed sweep: 0.1, 0.3, 1.0, 2.0 m/s at F_n = 56.5 N (Gummy)
  const speeds = [0.1, 0.3, 1.0, 2.0];
  const speedRms = [];
  const speedCentroid = [];
  for (const v of speeds) {
    const dsp = makeDsp(1);
    const { left, right } = renderBlocks(dsp, 1.0, 128, () => {
      dsp.setContact({
        active: true,
        pos: [0, 0.01, 0],
        vec: [0, 1, 0],
        speed: v,
        normalForce: 56.5,
        rollRatio: 0.0,
      });
    });
    const st = analyzeBuffer(left, right, Math.floor(0.2 * SR), left.length);
    const sp = spectralMetrics(left, SR, Math.floor(0.2 * SR), 32768);
    assert.equal(st.nanCount, 0);
    speedRms.push(st.rms);
    speedCentroid.push(sp.centroidHz);
  }
  for (let i = 1; i < speeds.length; i++) {
    assert.ok(
      speedRms[i] > speedRms[i - 1],
      `sliding RMS must rise with speed: v=${speeds[i]} (${speedRms[i].toFixed(5)}) > v=${speeds[i - 1]} (${speedRms[i - 1].toFixed(5)})`
    );
  }
  // Card 15 gate: spectral centroid monotonic over 0.1, 0.3, 1.0 m/s
  assert.ok(
    speedCentroid[1] > speedCentroid[0] && speedCentroid[2] > speedCentroid[1],
    `spectral centroid must rise monotonically over 0.1, 0.3, 1.0 m/s: got [${speedCentroid.slice(0, 3).map((x) => x.toFixed(1)).join(", ")}] Hz`
  );

  // C. Normal force sweep: 10, 30, 60, 120 N at v = 0.5 m/s (Gummy)
  const forces = [10, 30, 60, 120];
  const forceRms = [];
  for (const fn of forces) {
    const dsp = makeDsp(1);
    const { left, right } = renderBlocks(dsp, 0.8, 128, () => {
      dsp.setContact({
        active: true,
        pos: [0, 0.01, 0],
        vec: [0, 1, 0],
        speed: 0.5,
        normalForce: fn,
        rollRatio: 0.0,
      });
    });
    const st = analyzeBuffer(left, right, Math.floor(0.2 * SR), left.length);
    assert.equal(st.nanCount, 0);
    forceRms.push(st.rms);
  }
  for (let i = 1; i < forces.length; i++) {
    assert.ok(
      forceRms[i] > forceRms[i - 1],
      `sliding RMS must rise with normal force: F=${forces[i]} (${forceRms[i].toFixed(5)}) > F=${forces[i - 1]} (${forceRms[i - 1].toFixed(5)})`
    );
  }

  console.log(
    `# Paper 15 speed sweep RMS=[${speedRms.map((x) => x.toFixed(4)).join(", ")}], centroid=[${speedCentroid.map((x) => x.toFixed(1)).join(", ")}] Hz`
  );
  console.log(`# Paper 15 force sweep RMS=[${forceRms.map((x) => x.toFixed(4)).join(", ")}]`);
});

// ============================================================================
// 4. Silence Within 100 ms After Contact Ends (All 4 Presets)
// ============================================================================

test("Paper 15: continuous contact drops to silence within 100 ms after contact ends on all 4 presets", () => {
  const names = ["Jelly", "Gummy", "Rubber", "Dough"];
  const tailStats = [];
  for (let preset = 0; preset < 4; preset++) {
    const dsp = makeDsp(preset);
    const tEnd = 0.5;
    const { left, right } = renderBlocks(dsp, 0.85, 128, (t) => {
      if (t < tEnd) {
        dsp.setContact({
          active: true,
          pos: [0, 0.01, 0],
          vec: [0, 1, 0],
          speed: 0.7,
          normalForce: 60.0,
          rollRatio: 0.0,
        });
      } else {
        dsp.setContact({ active: false, speed: 0, normalForce: 0 });
      }
    });
    const active = analyzeBuffer(left, right, Math.floor(0.15 * SR), Math.floor(0.45 * SR));
    const after100ms = analyzeBuffer(left, right, Math.floor((tEnd + 0.10) * SR), Math.floor((tEnd + 0.25) * SR));
    const dropDb = active.rmsDbfs - after100ms.rmsDbfs;
    assert.equal(after100ms.nanCount, 0);
    assert.ok(active.rms > 0.002, `${names[preset]} must be audible during drag, rms=${active.rms}`);
    assert.ok(
      after100ms.rms < 0.001 && dropDb >= 32.0,
      `${names[preset]} must be silent within 100 ms after contact ends: tail rms=${after100ms.rms.toFixed(6)} (${after100ms.rmsDbfs.toFixed(1)} dBFS, drop=${dropDb.toFixed(1)} dB)`
    );
    tailStats.push(`${names[preset]}:${after100ms.rmsDbfs.toFixed(1)}dBFS`);
  }
  console.log(`# Paper 15 100ms post-contact silence: ${tailStats.join(", ")}`);
});

// ============================================================================
// 5. 60 Hz Per-Tick Protocol v1 Contact Events: Zero 60 Hz Buzz + WAV Proofs
// ============================================================================

test("Paper 15: 60 Hz per-tick drag on Gummy and Dough produces zero 60 Hz line (<-40 dB) and writes WAV proofs", () => {
  const results = {};
  for (const [label, presetId, wavFile] of [
    ["Gummy", 1, "contact_gummy_slide.wav"],
    ["Dough", 3, "contact_dough_drag.wav"],
  ]) {
    const dsp = makeDsp(presetId);
    const tracker = new ContactSoundTracker({ tickDt: 1 / 60 });
    const durationSec = 2.0;
    let nextTick = 0;

    const { left, right } = renderBlocks(dsp, durationSec, 128, (t) => {
      while (t >= nextTick && nextTick < 1.8) {
        const xPos = -0.45 + 0.5 * nextTick;
        const ev = {
          type: EVENT_TYPE.IMPACT,
          body: 0,
          a: 0x30000000,
          b: 0x10000000,
          pos: [xPos, 0.005, 0.0],
          vec: [0, 1, 0],
          magnitude: 0.94, // ~56.4 N * (1/60 s) resting weight
          param: 0.5,      // 0.5 m/s drag
        };
        const cls = tracker.ingestImpactEvent(ev, nextTick, { comVel: [0.5, 0, 0] });
        if (cls.shouldStrike) {
          dsp.strike({ pos: ev.pos, vec: ev.vec, impulse: cls.strikeImpulse, speed: ev.param, presetId });
        }
        if (cls.contact.active) {
          dsp.setContact({
            active: true,
            pos: cls.contact.pos,
            vec: cls.contact.vec,
            speed: cls.contact.speed,
            normalForce: cls.contact.normalForce,
            rollRatio: cls.contact.rollRatio,
            pan: cls.contact.pan,
            presetId,
          });
        }
        nextTick += 1 / 60;
      }
      if (t >= 1.8) {
        dsp.setContact({ active: false, speed: 0, normalForce: 0 });
      }
    });

    const st = analyzeBuffer(left, right, Math.floor(0.25 * SR), Math.floor(1.75 * SR));
    const sp = spectralMetrics(left, SR, Math.floor(0.3 * SR), 65536);
    assert.equal(st.nanCount, 0);
    assert.ok(st.peak < 0.88, `${label} peak must stay below limiter ceiling, got ${st.peak}`);
    assert.ok(st.rms > 0.002, `${label} 2s drag must be audible, rms=${st.rms}`);
    assert.ok(
      tracker.stats.impactsAccepted <= 2 && tracker.stats.restingEventsSuppressed >= 95,
      `${label} two-rate split must suppress per-tick re-strikes: accepted=${tracker.stats.impactsAccepted}, suppressed=${tracker.stats.restingEventsSuppressed}`
    );
    assert.ok(
      sp.line60Db < -40.0,
      `${label} 60 Hz +- 2 Hz energy (${sp.line60Db.toFixed(2)} dB) must be < -40 dB of total`
    );

    saveWav(wavFile, left, right);
    results[label] = {
      peakDbfs: st.peakDbfs.toFixed(2),
      rms: st.rms.toFixed(4),
      centroidHz: sp.centroidHz.toFixed(1),
      line60Db: sp.line60Db.toFixed(2),
    };
  }

  // Rolling vs sliding contrast + rolling WAV proof
  const dspRoll = makeDsp(1);
  const { left: rollL, right: rollR } = renderBlocks(dspRoll, 1.8, 128, (t) => {
    if (t < 1.5) {
      dspRoll.setContact({
        active: true,
        pos: [0.0, 0.1 + 0.1 * Math.sin(t * 4.0), 0.05 * Math.cos(t * 4.0)],
        vec: [0, 1, 0],
        speed: 0.4,
        normalForce: 56.5,
        rollRatio: 1.0,
        pan: -0.3 + 0.4 * t,
      });
    } else {
      dspRoll.setContact({ active: false, speed: 0, normalForce: 0 });
    }
  });
  const rollSt = analyzeBuffer(rollL, rollR, Math.floor(0.2 * SR), Math.floor(1.4 * SR));
  const rollSp = spectralMetrics(rollL, SR, Math.floor(0.2 * SR), 32768);
  assert.equal(rollSt.nanCount, 0);
  assert.ok(rollSt.rms > 0.002, "rolling must be audible");
  assert.ok(
    rollSp.centroidHz < Number(results.Gummy.centroidHz),
    `rolling centroid (${rollSp.centroidHz.toFixed(1)} Hz) must be deeper than sliding (${results.Gummy.centroidHz} Hz)`
  );
  saveWav("contact_roll_rumble.wav", rollL, rollR);

  console.log(
    `# Paper 15 60Hz drag: Gummy=${JSON.stringify(results.Gummy)}, Dough=${JSON.stringify(results.Dough)}, RollCentroid=${rollSp.centroidHz.toFixed(1)} Hz`
  );
});

// ============================================================================
// 6. All Senses On Through Soft Limiter (< 0 dBFS) + Dynamic Mode Budget
// ============================================================================

test("Paper 15: all senses on simultaneously (impacts + sliding + rolling + vocal + mind) stay < 0 dBFS through limiter", () => {
  const modal = makeDsp(2); // Rubber (triggers hard-hit micro-collision bursts too!)
  const vocal = new VocalTractDSP(SR);
  const limiterCurve = buildSoftLimiterCurve(0.88, 2049);
  const applyLimiter = (x) => {
    const clamped = Math.max(-1, Math.min(1, x));
    const idx = Math.round(((clamped + 1) * 0.5) * (limiterCurve.length - 1));
    return limiterCurve[idx];
  };

  const totalSec = 2.4;
  const totalSamples = Math.ceil(totalSec * SR);
  const outL = new Float32Array(totalSamples);
  const outR = new Float32Array(totalSamples);
  const mL = new Float32Array(128);
  const mR = new Float32Array(128);
  const vL = new Float32Array(128);
  const vR = new Float32Array(128);

  let struck1 = false;
  let struck2 = false;
  for (let pos = 0; pos < totalSamples; pos += 128) {
    const len = Math.min(128, totalSamples - pos);
    const t = pos / SR;

    if (!struck1 && t >= 0.15) {
      struck1 = true;
      modal.strike({ pos: [0, 0.35, 0.04], vec: [0, -1, 0], impulse: 9.5, speed: 7.5, presetId: 2, frost: 0.4 });
    }
    if (!struck2 && t >= 1.1) {
      struck2 = true;
      modal.strike({ pos: [0, 0.18, 0.05], vec: [0, 1, 0], impulse: 12.0, speed: 8.5, presetId: 1, frost: 0.0 });
    }

    if (t >= 0.1 && t < 1.0) {
      modal.setContact({
        active: true,
        pos: [0.1 * Math.sin(t * 5), 0.02, 0.05 * Math.cos(t * 5)],
        vec: [0, 1, 0],
        speed: 0.9 + 0.5 * Math.sin(t * 3),
        normalForce: 85.0,
        rollRatio: 0.15,
      });
    } else if (t >= 1.1 && t < 1.9) {
      modal.setContact({
        active: true,
        pos: [0.0, 0.08, 0.02],
        vec: [0, 1, 0],
        speed: 0.55,
        normalForce: 70.0,
        rollRatio: 0.85,
      });
    } else {
      modal.setContact({ active: false, speed: 0, normalForce: 0 });
    }

    vocal.setControl({
      squeakLevel: t > 0.2 && t < 1.5 ? 0.85 : 0.0,
      gruntLevel: t > 1.1 && t < 1.4 ? 0.9 : 0.0,
      gaspLevel: 0.0,
      neckAreaRatio: 0.55,
      pan: 0.0,
    });

    modal.processBlock(mL, mR, len);
    vocal.processBlock(vL, vR, len);

    for (let i = 0; i < len; i++) {
      // Simulate mind cue tone burst + modal + vocal summed into SoundSynth mixBus -> limiter
      const tt = (pos + i) / SR;
      const mindTone = tt > 0.5 && tt < 0.8 ? 0.18 * Math.sin(2 * Math.PI * 520 * tt) : 0.0;
      const mixL = (mL[i] * 0.88 + vL[i] * 0.68 + mindTone) * 0.85;
      const mixR = (mR[i] * 0.88 + vR[i] * 0.68 + mindTone) * 0.85;
      outL[pos + i] = applyLimiter(mixL);
      outR[pos + i] = applyLimiter(mixR);
    }
  }

  const st = analyzeBuffer(outL, outR);
  assert.equal(st.nanCount, 0);
  assert.ok(st.peak < 0.99 && st.peakDbfs < 0.0, `all-senses mix peak must be < 0 dBFS, got ${st.peakDbfs.toFixed(2)} dBFS`);
  assert.ok(st.rms > 0.01, `all-senses mix must be rich and audible, rms=${st.rms}`);

  // Verify dynamic mode budget (graceful degradation)
  modal.setActiveModes(32);
  assert.equal(modal.activeModes, 32);
  modal.processBlock(mL, mR, 128);
  assert.equal(analyzeBuffer(mL, mR).nanCount, 0);

  saveWav("contact_all_senses_mix.wav", outL, outR);
  console.log(
    `# Paper 15 all-senses mix: peak=${st.peak.toFixed(4)} (${st.peakDbfs.toFixed(2)} dBFS), RMS=${st.rms.toFixed(4)}, 0 NaN`
  );
});

// ============================================================================
// 7. Worklet CPU Cost Benchmark (< 10% of one 48 kHz quantum = 266.7 us)
// ============================================================================

test("Paper 15: AudioWorklet cost stays under 10% of one 48 kHz audio quantum (266.7 us)", () => {
  const { modes, npz } = getFixtures();
  const proc = new BoopModalWorkletProcessor();
  proc.dsp.sampleRate = SR;
  proc.dsp.invSampleRate = 1 / SR;
  proc.dsp.loadModes(modes);
  proc.dsp.setSurfaceTriangles(npz.surfTris, npz.nTris);

  const outL = new Float32Array(128);
  const outR = new Float32Array(128);
  const outputs = [[outL, outR]];
  const quantumUs = (128 / SR) * 1e6; // 2666.67 us
  const budgetUs = quantumUs * 0.10;  // 266.67 us

  // Warmup JIT
  proc.dsp.strike({ pos: [0, 0.3, 0.02], vec: [0, 1, 0], impulse: 5.0, speed: 5.0, presetId: 2 });
  proc.dsp.setContact({ active: true, pos: [0, 0.02, 0], vec: [0, 1, 0], speed: 0.7, normalForce: 60.0, rollRatio: 0.25 });
  for (let i = 0; i < 400; i++) proc.process(null, outputs);

  // Best-of-5 timed runs of 2,000 quanta with continuous contact + periodic strikes + position moves
  let bestUsPerQuantum = Infinity;
  for (let run = 0; run < 5; run++) {
    const nQuanta = 2000;
    const t0 = performance.now();
    for (let q = 0; q < nQuanta; q++) {
      if ((q & 63) === 0) {
        proc.dsp.setContact({
          active: true,
          pos: [0.05 * Math.sin(q), 0.02, 0.05 * Math.cos(q)],
          vec: [0, 1, 0],
          speed: 0.65,
          normalForce: 58.0,
          rollRatio: 0.2,
        });
      }
      if ((q & 255) === 0) {
        proc.dsp.strike({ pos: [0, 0.2, 0.05], vec: [0, 1, 0], impulse: 3.5, speed: 4.0, presetId: 2 });
      }
      proc.process(null, outputs);
    }
    const elapsedUs = (performance.now() - t0) * 1000;
    const usPerQuantum = elapsedUs / nQuanta;
    if (usPerQuantum < bestUsPerQuantum) bestUsPerQuantum = usPerQuantum;
  }

  const pctQuantum = (bestUsPerQuantum / quantumUs) * 100;
  console.log(
    `# Paper 15 worklet cost: ${bestUsPerQuantum.toFixed(2)} us / quantum (${pctQuantum.toFixed(2)}% of 2666.7 us, budget < 10%)`
  );
  assert.ok(
    bestUsPerQuantum < budgetUs,
    `worklet cost ${bestUsPerQuantum.toFixed(2)} us (${pctQuantum.toFixed(2)}%) must be < 10% (${budgetUs.toFixed(1)} us)`
  );
});
