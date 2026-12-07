/**
 * Offline DSP renderer, spectral analyzer, and WAV exporter for C4 (Modal Synth)
 * and C6 (Vocal Tract) using Boop's real mesh (`assets/boop/boop.npz`) and modal
 * table (`client/assets/boop_modes.bin`).
 *
 * Writes 16-bit PCM stereo WAV files under `tests/e2e/out/` so the owner can listen,
 * and returns exact measured metrics (peak dBFS, RMS, spectral centroid Hz, decay
 * time ms, NaN count, and CPU microseconds per 128-sample audio block).
 */

import fs from "node:fs";
import path from "node:path";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";

import { ModalSynthDSP, parseModesBinary } from "../../client/src/modal_synth_core.js";
import { VocalTractController } from "../../client/src/vocal_tract.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const OUT_DIR = path.join(__dirname, "out");
export const MODES_BIN_PATH = path.join(REPO_ROOT, "client", "assets", "boop_modes.bin");
export const BOOP_NPZ_PATH = path.join(REPO_ROOT, "assets", "boop", "boop.npz");

/**
 * Load uncompressed .npz (ZIP stored entries of .npy arrays) in pure Node.
 * Supports `<f4`, `<i4`, `|i1` dtypes used by `assets/boop/boop.npz`.
 */
export function loadBoopNpz(npzPath = BOOP_NPZ_PATH) {
  const buf = fs.readFileSync(npzPath);
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const entries = {};
  // Locate ZIP End of Central Directory (EOCD) signature 0x06054b50
  let eocdOff = -1;
  for (let p = buf.byteLength - 22; p >= Math.max(0, buf.byteLength - 65558); p--) {
    if (view.getUint32(p, true) === 0x06054b50) {
      eocdOff = p;
      break;
    }
  }
  if (eocdOff < 0) {
    throw new Error("Invalid ZIP/NPZ: EOCD not found");
  }
  const cdCount = view.getUint16(eocdOff + 10, true);
  let cdOff = view.getUint32(eocdOff + 16, true);

  for (let e = 0; e < cdCount; e++) {
    if (view.getUint32(cdOff, true) !== 0x02014b50) break;
    const comp = view.getUint16(cdOff + 10, true);
    const compSize = view.getUint32(cdOff + 20, true);
    const nameLen = view.getUint16(cdOff + 28, true);
    const extraLen = view.getUint16(cdOff + 30, true);
    const commentLen = view.getUint16(cdOff + 32, true);
    const localHdrOff = view.getUint32(cdOff + 42, true);
    const name = buf.subarray(cdOff + 46, cdOff + 46 + nameLen).toString("utf8");
    cdOff += 46 + nameLen + extraLen + commentLen;

    if (comp !== 0) {
      throw new Error(`Unsupported compressed npz entry ${name} (method=${comp})`);
    }
    const locNameLen = view.getUint16(localHdrOff + 26, true);
    const locExtraLen = view.getUint16(localHdrOff + 28, true);
    const dataOff = localHdrOff + 30 + locNameLen + locExtraLen;
    const raw = buf.subarray(dataOff, dataOff + compSize);

    // Parse .npy header (magic \x93NUMPY)
    const major = raw[6];
    const hdrLen = major >= 2 ? raw.readUInt32LE(8) : raw.readUInt16LE(8);
    const hdrStart = major >= 2 ? 12 : 10;
    const hdrText = raw.subarray(hdrStart, hdrStart + hdrLen).toString("latin1");
    const payloadStart = hdrStart + hdrLen;
    const descrMatch = hdrText.match(/'descr':\s*'([^']+)'/);
    const shapeMatch = hdrText.match(/'shape':\s*\(([^)]*)\)/);
    const descr = descrMatch ? descrMatch[1] : "";
    const shape = shapeMatch
      ? shapeMatch[1]
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean)
          .map(Number)
      : [];
    const totalCount = shape.reduce((a, b) => a * b, 1);
    const payloadBuf = raw.buffer.slice(
      raw.byteOffset + payloadStart,
      raw.byteOffset + raw.byteLength
    );

    let typed;
    if (descr === "<f4") typed = new Float32Array(payloadBuf, 0, totalCount);
    else if (descr === "<i4") typed = new Int32Array(payloadBuf, 0, totalCount);
    else if (descr === "|i1") typed = new Int8Array(payloadBuf, 0, totalCount);
    else throw new Error(`Unsupported npy dtype ${descr} for ${name}`);

    entries[name.replace(/\.npy$/, "")] = { data: typed, shape };
  }

  // Compute per-vertex majority part from tet_part (matching build_modes.py)
  const verts = entries.verts.data;
  const nVerts = entries.verts.shape[0];
  const tets = entries.tets.data;
  const nTets = entries.tets.shape[0];
  const tetPart = entries.tet_part.data;
  const surfTris = new Uint32Array(entries.surf_tris.data);
  const nTris = entries.surf_tris.shape[0];

  const votes = new Int32Array(nVerts * 7);
  for (let t = 0; t < nTets; t++) {
    const p = Math.max(0, Math.min(6, tetPart[t]));
    for (let c = 0; c < 4; c++) {
      votes[tets[t * 4 + c] * 7 + p]++;
    }
  }
  const vertPart = new Uint8Array(nVerts);
  for (let v = 0; v < nVerts; v++) {
    let bestP = 0;
    let bestV = -1;
    const o = v * 7;
    for (let p = 0; p < 7; p++) {
      if (votes[o + p] > bestV) {
        bestV = votes[o + p];
        bestP = p;
      }
    }
    vertPart[v] = bestP;
  }
  const piece = new Uint16Array(nVerts); // all 0 (intact single piece)
  return { verts, nVerts, tets, nTets, surfTris, nTris, tetPart, vertPart, piece };
}

/**
 * Encode stereo (or mono) Float32Arrays [-1, 1] into a standard 16-bit PCM WAV Buffer.
 */
export function encodeWav16(channels, sampleRate) {
  const numChannels = channels.length;
  const numFrames = channels[0].length;
  const bytesPerSample = 2;
  const dataBytes = numFrames * numChannels * bytesPerSample;
  const out = Buffer.alloc(44 + dataBytes);

  out.write("RIFF", 0, "ascii");
  out.writeUInt32LE(36 + dataBytes, 4);
  out.write("WAVE", 8, "ascii");
  out.write("fmt ", 12, "ascii");
  out.writeUInt32LE(16, 16); // PCM chunk size
  out.writeUInt16LE(1, 20); // AudioFormat = PCM
  out.writeUInt16LE(numChannels, 22);
  out.writeUInt32LE(sampleRate, 24);
  out.writeUInt32LE(sampleRate * numChannels * bytesPerSample, 28);
  out.writeUInt16LE(numChannels * bytesPerSample, 32);
  out.writeUInt16LE(16, 34); // BitsPerSample
  out.write("data", 36, "ascii");
  out.writeUInt32LE(dataBytes, 40);

  let pos = 44;
  for (let i = 0; i < numFrames; i++) {
    for (let c = 0; c < numChannels; c++) {
      const s = Math.max(-1, Math.min(1, channels[c][i]));
      const v = s < 0 ? Math.round(s * 32768) : Math.round(s * 32767);
      out.writeInt16LE(v, pos);
      pos += 2;
    }
  }
  return out;
}

/**
 * In-place radix-2 Cooley-Tukey FFT (power-of-two length) for exact spectral centroid.
 */
function fftRadix2(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      let tmp = re[i];
      re[i] = re[j];
      re[j] = tmp;
      tmp = im[i];
      im[i] = im[j];
      im[j] = tmp;
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2.0 * Math.PI) / len;
    const wLenRe = Math.cos(ang);
    const wLenIm = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let wRe = 1.0;
      let wIm = 0.0;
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
        const nextWRe = wRe * wLenRe - wIm * wLenIm;
        wIm = wRe * wLenIm + wIm * wLenRe;
        wRe = nextWRe;
      }
    }
  }
}

/**
 * Measure peak, peak dBFS, RMS, NaN/Inf count, spectral centroid (Hz), and
 * -20 dB envelope decay time (ms) on a stereo signal.
 */
export function measureSignalMetrics(left, right, sampleRate, startSec = 0, endSec = left.length / sampleRate) {
  const i0 = Math.max(0, Math.floor(startSec * sampleRate));
  const i1 = Math.min(left.length, Math.ceil(endSec * sampleRate));
  const len = Math.max(0, i1 - i0);

  let peak = 0;
  let sumSq = 0;
  let nanCount = 0;
  let peakIdx = i0;

  for (let i = i0; i < i1; i++) {
    const a = left[i];
    const b = right[i];
    if (!Number.isFinite(a) || !Number.isFinite(b)) {
      nanCount++;
      continue;
    }
    const m = Math.max(Math.abs(a), Math.abs(b));
    if (m > peak) {
      peak = m;
      peakIdx = i;
    }
    sumSq += 0.5 * (a * a + b * b);
  }
  const rms = len > 0 ? Math.sqrt(sumSq / len) : 0;
  const peakDbfs = peak > 0 ? 20.0 * Math.log10(peak) : -Infinity;

  // Spectral centroid over Hann-windowed mono power spectrum (power-of-two FFT up to 16384)
  let fftN = 1024;
  while (fftN < len && fftN < 16384) fftN <<= 1;
  const re = new Float64Array(fftN);
  const im = new Float64Array(fftN);
  const copyLen = Math.min(len, fftN);
  for (let i = 0; i < copyLen; i++) {
    const w = 0.5 * (1.0 - Math.cos((2.0 * Math.PI * i) / Math.max(1, copyLen - 1)));
    re[i] = 0.5 * (left[i0 + i] + right[i0 + i]) * w;
  }
  fftRadix2(re, im);

  let num = 0;
  let den = 0;
  const binHz = sampleRate / fftN;
  const half = fftN >> 1;
  for (let k = 1; k < half; k++) {
    const f = k * binHz;
    if (f < 25.0) continue; // exclude sub-25 Hz DC/infrasonic leak from audible pitch centroid
    const mag = Math.hypot(re[k], im[k]);
    num += f * mag;
    den += mag;
  }
  const centroidHz = den > 1e-12 ? num / den : 0;

  // Decay time T20 (ms from peak RMS window to -20 dB below peak RMS, 10 ms sliding windows)
  const winSamples = Math.max(64, Math.round(0.01 * sampleRate));
  const hopSamples = Math.max(32, Math.round(0.005 * sampleRate));
  let maxEnv = 0;
  let maxEnvIdx = i0;
  const envPoints = [];
  for (let p = i0; p + winSamples <= i1; p += hopSamples) {
    let s2 = 0;
    for (let k = 0; k < winSamples; k++) {
      const m = 0.5 * (left[p + k] + right[p + k]);
      s2 += m * m;
    }
    const e = Math.sqrt(s2 / winSamples);
    envPoints.push({ idx: p, env: e });
    if (e > maxEnv) {
      maxEnv = e;
      maxEnvIdx = p;
    }
  }
  const thresh20 = maxEnv * 0.1; // -20 dB
  let decay20Ms = ((i1 - maxEnvIdx) / sampleRate) * 1000.0;
  if (maxEnv > 1e-6) {
    // Find last frame above -20 dB after peak
    let lastAbove = maxEnvIdx;
    for (const pt of envPoints) {
      if (pt.idx >= maxEnvIdx && pt.env >= thresh20) {
        lastAbove = pt.idx + winSamples;
      }
    }
    decay20Ms = ((lastAbove - maxEnvIdx) / sampleRate) * 1000.0;
  } else {
    decay20Ms = 0;
  }

  return {
    peak: Number(peak.toFixed(5)),
    peakDbfs: Number.isFinite(peakDbfs) ? Number(peakDbfs.toFixed(2)) : -Infinity,
    rms: Number(rms.toFixed(5)),
    centroidHz: Number(centroidHz.toFixed(1)),
    decay20Ms: Number(decay20Ms.toFixed(1)),
    nanCount,
    peakOffsetMs: Number((((peakIdx - i0) / sampleRate) * 1000.0).toFixed(2)),
  };
}

/** Pick canonical forehead, belly, and left-hand vertices from parsed BMOD modes. */
export function findCanonicalHitSites(modes) {
  const sp = modes.surfPos;
  const parts = modes.surfPart;
  let headIdx = -1;
  let headMaxZ = -Infinity;
  let bellyIdx = -1;
  let bellyMaxZ = -Infinity;
  let handIdx = -1;
  let handMaxX = -Infinity;

  for (let i = 0; i < modes.nSurf; i++) {
    const p = parts[i];
    const x = sp[i * 3];
    const z = sp[i * 3 + 2];
    if (p === 0 && z > headMaxZ) {
      headMaxZ = z;
      headIdx = i;
    } else if (p === 1 && z > bellyMaxZ) {
      bellyMaxZ = z;
      bellyIdx = i;
    } else if (p === 3 && x > handMaxX) {
      handMaxX = x;
      handIdx = i;
    }
  }
  return {
    head: { surfIdx: headIdx, pos: [sp[headIdx * 3], sp[headIdx * 3 + 1], sp[headIdx * 3 + 2]], vec: [0, 0, -1] },
    belly: { surfIdx: bellyIdx, pos: [sp[bellyIdx * 3], sp[bellyIdx * 3 + 1], sp[bellyIdx * 3 + 2]], vec: [0, 0, -1] },
    hand: { surfIdx: handIdx, pos: [sp[handIdx * 3], sp[handIdx * 3 + 1], sp[handIdx * 3 + 2]], vec: [-1, 0, 0] },
  };
}

function renderModalSequence(modes, events, durationSec, sampleRate = 48000, blockSize = 128) {
  const dsp = new ModalSynthDSP(sampleRate);
  dsp.loadModes(modes);

  const totalSamples = Math.ceil(durationSec * sampleRate);
  const left = new Float32Array(totalSamples);
  const right = new Float32Array(totalSamples);
  const blkL = new Float32Array(blockSize);
  const blkR = new Float32Array(blockSize);

  const sorted = events.slice().sort((a, b) => a.timeSec - b.timeSec);
  let evIdx = 0;
  let blockCount = 0;
  const t0 = performance.now();

  for (let pos = 0; pos < totalSamples; pos += blockSize) {
    const len = Math.min(blockSize, totalSamples - pos);
    const tEnd = (pos + len) / sampleRate;
    while (evIdx < sorted.length && sorted[evIdx].timeSec < tEnd) {
      dsp.strike(sorted[evIdx].strike);
      evIdx++;
    }
    dsp.processBlock(blkL, blkR, len);
    left.set(blkL.subarray(0, len), pos);
    right.set(blkR.subarray(0, len), pos);
    blockCount++;
  }
  const elapsedMs = performance.now() - t0;
  const usPerBlock = (elapsedMs * 1000.0) / Math.max(1, blockCount);
  return { left, right, sampleRate, usPerBlock };
}

/**
 * Render all C4 modal synthesiser WAVs and return exact measured metrics.
 */
export function renderModalProofWavs(writeFiles = true) {
  const raw = fs.readFileSync(MODES_BIN_PATH);
  const modes = parseModesBinary(raw);
  const sites = findCanonicalHitSites(modes);
  const sr = 48000;
  const impulses = [0.3, 1.5, 6.0];
  const speeds = [1.0, 3.0, 6.5];

  if (writeFiles) fs.mkdirSync(OUT_DIR, { recursive: true });

  const siteResults = {};
  const wavPaths = {};
  let blockUsSum = 0;
  let blockUsCount = 0;

  // 1. Strikes at head, belly, hand across three impulses (0.3, 1.5, 6.0 N*s)
  for (const [siteName, site] of Object.entries(sites)) {
    const events = impulses.map((imp, idx) => ({
      timeSec: 0.05 + idx * 0.75,
      strike: {
        pos: site.pos,
        vec: site.vec,
        impulse: imp,
        speed: speeds[idx],
        presetId: 1, // Gummy
        frost: 0,
        stretch: 0,
        pieceVolumeRatio: 1.0,
        pan: siteName === "hand" ? -0.35 : 0.0,
      },
    }));
    const dur = 2.4;
    const { left, right, usPerBlock } = renderModalSequence(modes, events, dur, sr);
    blockUsSum += usPerBlock;
    blockUsCount++;

    const globalMetrics = measureSignalMetrics(left, right, sr);
    const perImpulse = impulses.map((imp, idx) => ({
      impulse: imp,
      ...measureSignalMetrics(left, right, sr, 0.05 + idx * 0.75, 0.05 + idx * 0.75 + 0.65),
    }));

    siteResults[siteName] = { global: globalMetrics, perImpulse };
    if (writeFiles) {
      const p = path.join(OUT_DIR, `modal_${siteName}_impulses.wav`);
      fs.writeFileSync(p, encodeWav16([left, right], sr));
      wavPaths[`modal_${siteName}`] = path.relative(REPO_ROOT, p).replace(/\\/g, "/");
    }
  }

  // 2. Material & frost comparison on belly (Jelly, Gummy, Rubber, Dough, Frozen Gummy)
  const matCases = [
    { name: "jelly", presetId: 0, frost: 0.0 },
    { name: "gummy", presetId: 1, frost: 0.0 },
    { name: "rubber", presetId: 2, frost: 0.0 },
    { name: "dough", presetId: 3, frost: 0.0 },
    { name: "frozen_gummy", presetId: 1, frost: 0.95 },
  ];
  const matEvents = matCases.map((mc, idx) => ({
    timeSec: 0.05 + idx * 0.85,
    strike: {
      pos: sites.belly.pos,
      vec: sites.belly.vec,
      impulse: 2.0,
      speed: 3.5,
      presetId: mc.presetId,
      frost: mc.frost,
      pieceVolumeRatio: 1.0,
    },
  }));
  const matRender = renderModalSequence(modes, matEvents, 4.4, sr);
  blockUsSum += matRender.usPerBlock;
  blockUsCount++;
  const materialResults = {};
  matCases.forEach((mc, idx) => {
    materialResults[mc.name] = measureSignalMetrics(
      matRender.left,
      matRender.right,
      sr,
      0.05 + idx * 0.85,
      0.05 + idx * 0.85 + 0.75
    );
  });
  if (writeFiles) {
    const p = path.join(OUT_DIR, "modal_materials_and_frost.wav");
    fs.writeFileSync(p, encodeWav16([matRender.left, matRender.right], sr));
    wavPaths.modal_materials = path.relative(REPO_ROOT, p).replace(/\\/g, "/");
  }

  // 3. Torn-piece volume comparison (Full Boop 1.00, Torn Head 0.380, Torn Arm 0.066)
  const pieceCases = [
    { name: "full_body", volumeRatio: 1.0 },
    { name: "torn_head", volumeRatio: 0.38 },
    { name: "torn_arm", volumeRatio: 0.066 },
  ];
  const pieceEvents = pieceCases.map((pc, idx) => ({
    timeSec: 0.05 + idx * 0.75,
    strike: {
      pos: sites.belly.pos,
      vec: sites.belly.vec,
      impulse: 2.0,
      speed: 3.5,
      presetId: 1,
      frost: 0.0,
      pieceVolumeRatio: pc.volumeRatio,
    },
  }));
  const pieceRender = renderModalSequence(modes, pieceEvents, 2.4, sr);
  blockUsSum += pieceRender.usPerBlock;
  blockUsCount++;
  const pieceResults = {};
  pieceCases.forEach((pc, idx) => {
    pieceResults[pc.name] = measureSignalMetrics(
      pieceRender.left,
      pieceRender.right,
      sr,
      0.05 + idx * 0.75,
      0.05 + idx * 0.75 + 0.65
    );
  });
  if (writeFiles) {
    const p = path.join(OUT_DIR, "modal_piece_sizes.wav");
    fs.writeFileSync(p, encodeWav16([pieceRender.left, pieceRender.right], sr));
    wavPaths.modal_pieces = path.relative(REPO_ROOT, p).replace(/\\/g, "/");
  }

  return {
    sites: siteResults,
    materials: materialResults,
    pieces: pieceResults,
    usPer128Block: Number((blockUsSum / Math.max(1, blockUsCount)).toFixed(2)),
    wavPaths,
  };
}

/**
 * Helper to deform Boop's real mesh positions for a vocal-tract scenario:
 * - torsoScale: isotropic radial/vertical scale around torso centroid (squeezes belly!)
 * - neckRadialScale: radial scale around neck centroid (pinches neck!)
 */
function deformBoopForVocal(mesh, outPos, torsoScale, neckRadialScale) {
  const rest = mesh.verts;
  const part = mesh.vertPart;
  const n = mesh.nVerts;
  // Torso centroid ~ (0, 0.195, 0), neck centroid ~ (0, 0.259, 0)
  const tx = 0.0;
  const ty = 0.195;
  const tz = 0.0;
  const ny = 0.2594;

  for (let i = 0; i < n; i++) {
    const o = i * 3;
    let x = rest[o];
    let y = rest[o + 1];
    let z = rest[o + 2];
    const p = part[i];
    if (p === 1) {
      x = tx + (x - tx) * torsoScale;
      y = ty + (y - ty) * (0.5 + 0.5 * torsoScale);
      z = tz + (z - tz) * torsoScale;
    }
    // Smooth Gaussian neck pinch band around y = 0.2594 m
    const dyNeck = (y - ny) / 0.028;
    const wNeck = Math.exp(-0.5 * dyNeck * dyNeck);
    const rScale = 1.0 + (neckRadialScale - 1.0) * wNeck;
    x *= rScale;
    z *= rScale;

    outPos[o] = x;
    outPos[o + 1] = y;
    outPos[o + 2] = z;
  }
}

/**
 * Render all C6 vocal-tract WAVs on Boop's real mesh (`assets/boop/boop.npz`)
 * and return exact measured metrics.
 */
export function renderVocalProofWavs(writeFiles = true) {
  const mesh = loadBoopNpz();
  const sr = 48000;
  const blockSize = 128;
  const simHz = 60;
  const samplesPerFrame = Math.round(sr / simHz);
  if (writeFiles) fs.mkdirSync(OUT_DIR, { recursive: true });

  const scenarios = [
    {
      name: "vocal_belly_squeak",
      durationSec: 1.2,
      evalFrame(t, piece) {
        piece.fill(0);
        // Smooth belly squeeze from t=0.08..0.68 s (scale 1.0 -> 0.72), then release
        let torsoScale = 1.0;
        if (t >= 0.08 && t <= 0.68) {
          const u = (t - 0.08) / 0.6;
          torsoScale = 1.0 - 0.28 * u;
        } else if (t > 0.68) {
          const u = Math.min(1, (t - 0.68) / 0.35);
          torsoScale = 0.72 + 0.28 * u;
        }
        return { torsoScale, neckRadialScale: 1.0 };
      },
    },
    {
      name: "vocal_neck_pinch_squeak",
      durationSec: 1.2,
      evalFrame(t, piece) {
        piece.fill(0);
        // Same belly squeeze while neck is pinched to 55% radius (~30% cross-section area!)
        let torsoScale = 1.0;
        if (t >= 0.08 && t <= 0.68) {
          const u = (t - 0.08) / 0.6;
          torsoScale = 1.0 - 0.28 * u;
        } else if (t > 0.68) {
          const u = Math.min(1, (t - 0.68) / 0.35);
          torsoScale = 0.72 + 0.28 * u;
        }
        return { torsoScale, neckRadialScale: 0.58 };
      },
    },
    {
      name: "vocal_slam_grunt",
      durationSec: 0.9,
      evalFrame(t, piece) {
        piece.fill(0);
        // Rapid high-rate floor slam compression over 0.07 s (t=0.08..0.15 s)
        let torsoScale = 1.0;
        if (t >= 0.08 && t <= 0.15) {
          const u = (t - 0.08) / 0.07;
          torsoScale = 1.0 - 0.26 * u;
        } else if (t > 0.15) {
          const u = Math.min(1, (t - 0.15) / 0.25);
          torsoScale = 0.74 + 0.26 * u;
        }
        return { torsoScale, neckRadialScale: 1.05 };
      },
    },
    {
      name: "vocal_head_tear_gasp",
      durationSec: 1.0,
      evalFrame(t, piece) {
        // Squeezing belly, then at t=0.35 s head tears off into piece 1!
        let torsoScale = 1.0;
        if (t >= 0.05 && t <= 0.75) {
          const u = (t - 0.05) / 0.7;
          torsoScale = 1.0 - 0.30 * u;
        } else if (t > 0.75) {
          torsoScale = 0.70;
        }
        for (let v = 0; v < mesh.nVerts; v++) {
          piece[v] = t >= 0.35 && mesh.vertPart[v] === 0 ? 1 : 0;
        }
        return { torsoScale, neckRadialScale: 0.85 };
      },
    },
  ];

  const posScratch = new Float32Array(mesh.verts.length);
  const pieceScratch = new Uint16Array(mesh.nVerts);
  const results = {};
  const wavPaths = {};
  let blockUsSum = 0;
  let blockUsCount = 0;

  for (const sc of scenarios) {
    const ctrl = new VocalTractController({ sampleRate: sr });
    const topoSummary = ctrl.buildFromTopology({
      tri: mesh.surfTris,
      restPos: mesh.verts,
      part: mesh.vertPart,
      piece: mesh.piece,
      nTris: mesh.nTris,
      nVerts: mesh.nVerts,
    });

    const totalFrames = Math.ceil(sc.durationSec * simHz);
    const totalSamples = totalFrames * samplesPerFrame;
    const left = new Float32Array(totalSamples);
    const right = new Float32Array(totalSamples);
    const blkL = new Float32Array(blockSize);
    const blkR = new Float32Array(blockSize);

    let peakAirflow = 0;
    let peakSqueak = 0;
    let peakGrunt = 0;
    let minVolRatio = 1.0;
    let minNeckRatio = 1.0;
    let airflowAfterDetach = 0;
    let blockCount = 0;

    const tStart = performance.now();
    for (let f = 0; f < totalFrames; f++) {
      const t = f / simHz;
      const { torsoScale, neckRadialScale } = sc.evalFrame(t, pieceScratch);
      deformBoopForVocal(mesh, posScratch, torsoScale, neckRadialScale);
      const m = ctrl.updateFrame(posScratch, pieceScratch, 1.0 / simHz, { discontinuity: f === 0 });
      if (m.airflow > peakAirflow) peakAirflow = m.airflow;
      if (m.squeakLevel > peakSqueak) peakSqueak = m.squeakLevel;
      if (m.gruntLevel > peakGrunt) peakGrunt = m.gruntLevel;
      if (m.volumeRatio < minVolRatio) minVolRatio = m.volumeRatio;
      if (m.neckAreaRatio < minNeckRatio) minNeckRatio = m.neckAreaRatio;
      if (!m.intact && t > 0.5) airflowAfterDetach = Math.max(airflowAfterDetach, m.airflow);

      const frameStart = f * samplesPerFrame;
      for (let off = 0; off < samplesPerFrame; off += blockSize) {
        const len = Math.min(blockSize, samplesPerFrame - off);
        ctrl.dsp.processBlock(blkL, blkR, len);
        left.set(blkL.subarray(0, len), frameStart + off);
        right.set(blkR.subarray(0, len), frameStart + off);
        blockCount++;
      }
    }
    const elapsedMs = performance.now() - tStart;
    blockUsSum += (elapsedMs * 1000.0) / Math.max(1, blockCount);
    blockUsCount++;

    const audio = measureSignalMetrics(left, right, sr);
    const postDetach =
      sc.name === "vocal_head_tear_gasp"
        ? measureSignalMetrics(left, right, sr, 0.55, sc.durationSec)
        : null;

    results[sc.name] = {
      topoSummary: {
        nTorsoTris: topoSummary.nTorsoTris,
        nNeckVerts: topoSummary.nNeckVerts,
        restVolumeL: Number((topoSummary.restVolume * 1e3).toFixed(3)),
        restNeckAreaCm2: Number((topoSummary.restNeckArea * 1e4).toFixed(2)),
      },
      minVolRatio: Number(minVolRatio.toFixed(3)),
      minNeckRatio: Number(minNeckRatio.toFixed(3)),
      peakAirflow: Number(peakAirflow.toFixed(3)),
      peakSqueak: Number(peakSqueak.toFixed(3)),
      peakGrunt: Number(peakGrunt.toFixed(3)),
      airflowAfterDetach,
      audio,
      postDetachAudio: postDetach,
    };

    if (writeFiles) {
      const p = path.join(OUT_DIR, `${sc.name}.wav`);
      fs.writeFileSync(p, encodeWav16([left, right], sr));
      wavPaths[sc.name] = path.relative(REPO_ROOT, p).replace(/\\/g, "/");
    }
  }

  return {
    scenarios: results,
    usPer128Block: Number((blockUsSum / Math.max(1, blockUsCount)).toFixed(2)),
    wavPaths,
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  const modal = renderModalProofWavs(true);
  const vocal = renderVocalProofWavs(true);
  console.log("=== C4 MODAL SYNTH ===");
  console.log(JSON.stringify(modal, null, 2));
  console.log("=== C6 VOCAL TRACT ===");
  console.log(JSON.stringify(vocal, null, 2));
}
