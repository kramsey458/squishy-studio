/**
 * Node tests for client/src/skin_waves.js (research card 01, Dynamic Kelvinlets).
 *
 * - The closed form matches an independent result: its time integral is the
 *   regularised static Kelvinlet (de Goes and James 2017).
 * - The front reaches distance r at r / c within one frame, for S and P waves.
 * - The amplitude of the S-wave front falls as 1 / r (far field).
 * - The bounds hold on Boop's real mesh for any impulse; no NaN.
 * - Gating, pool, life time, complementary projection, hybrid distance.
 * - The float32 form of the vertex shader stays close to the float64 form.
 * - The measured cost on Boop's 3,004 vertices (3,052 surface triangles).
 *
 * Run: node --test tests/e2e/test_skin_waves.mjs
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  SKIN_WAVE_MATERIALS,
  SkinWaves,
  kelvinW,
  kelvinWdr,
  kelvinletAB,
  staticKelvinletAB,
  waveSpeeds,
} from "../../client/src/skin_waves.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const FRAME = 1 / 60;

// ---------------------------------------------------------------- Boop mesh
/** Read the stored (uncompressed) arrays of assets/boop/boop.npz. */
function loadBoop() {
  const buf = readFileSync(join(HERE, "..", "..", "assets", "boop", "boop.npz"));
  const out = {};
  let off = 0;
  while (off + 30 <= buf.length && buf.readUInt32LE(off) === 0x04034b50) {
    const method = buf.readUInt16LE(off + 8);
    const csize = buf.readUInt32LE(off + 18);
    const nlen = buf.readUInt16LE(off + 26);
    const xlen = buf.readUInt16LE(off + 28);
    const name = buf.toString("utf8", off + 30, off + 30 + nlen);
    const dataStart = off + 30 + nlen + xlen;
    let size = csize;
    if (size === 0xffffffff) {
      // zip64 extra field: original size then compressed size (8 bytes each)
      size = Number(buf.readBigUInt64LE(off + 30 + nlen + 4 + 8));
    }
    assert.equal(method, 0, "npz entries are stored");
    const npy = buf.subarray(dataStart, dataStart + size);
    const hlen = npy.readUInt16LE(8);
    const header = npy.toString("latin1", 10, 10 + hlen);
    const descr = /'descr':\s*'([^']+)'/.exec(header)[1];
    const shape = /'shape':\s*\(([^)]*)\)/.exec(header)[1].split(",").filter((s) => s.trim()).map(Number);
    const body = npy.subarray(10 + hlen);
    const ab = body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength);
    const arr = descr === "<f4" ? new Float32Array(ab) : descr === "<i4" ? new Int32Array(ab) : new Int8Array(ab);
    out[name.replace(/\.npy$/, "")] = { arr, shape };
    off = dataStart + size;
  }
  return out;
}

const BOOP = loadBoop();
const POS = BOOP.verts.arr;
const NV = BOOP.verts.shape[0];
const TRIS = Uint32Array.from(BOOP.surf_tris.arr);
const NT = BOOP.surf_tris.shape[0];

function vertexNormals(pos, tris, nv) {
  const nrm = new Float32Array(nv * 3);
  for (let t = 0; t < tris.length / 3; t++) {
    const a = tris[3 * t], b = tris[3 * t + 1], c = tris[3 * t + 2];
    const ux = pos[3 * b] - pos[3 * a], uy = pos[3 * b + 1] - pos[3 * a + 1], uz = pos[3 * b + 2] - pos[3 * a + 2];
    const vx = pos[3 * c] - pos[3 * a], vy = pos[3 * c + 1] - pos[3 * a + 1], vz = pos[3 * c + 2] - pos[3 * a + 2];
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    for (const v of [a, b, c]) { nrm[3 * v] += nx; nrm[3 * v + 1] += ny; nrm[3 * v + 2] += nz; }
  }
  // Orientation: outward on average (away from the centroid).
  let cx = 0, cy = 0, cz = 0;
  for (let i = 0; i < nv; i++) { cx += pos[3 * i]; cy += pos[3 * i + 1]; cz += pos[3 * i + 2]; }
  cx /= nv; cy /= nv; cz /= nv;
  let dot = 0;
  for (let i = 0; i < nv; i++) {
    dot += nrm[3 * i] * (pos[3 * i] - cx) + nrm[3 * i + 1] * (pos[3 * i + 1] - cy) + nrm[3 * i + 2] * (pos[3 * i + 2] - cz);
  }
  const sgn = dot >= 0 ? 1 : -1;
  for (let i = 0; i < nv; i++) {
    const l = Math.hypot(nrm[3 * i], nrm[3 * i + 1], nrm[3 * i + 2]);
    if (l > 0) { nrm[3 * i] *= sgn / l; nrm[3 * i + 1] *= sgn / l; nrm[3 * i + 2] *= sgn / l; }
  }
  return nrm;
}
const NRM = vertexNormals(POS, TRIS, NV);

/** Surface vertex with the lowest y (a floor hit) and its inward normal. */
function floorHit(impulse = 17, speed = 3) {
  let best = -1;
  for (let t = 0; t < TRIS.length; t++) {
    const v = TRIS[t];
    if (best < 0 || POS[3 * v + 1] < POS[3 * best + 1]) best = v;
  }
  return {
    type: 1,
    a: 0x30000000,
    b: 0x10000000,
    pos: [POS[3 * best], POS[3 * best + 1], POS[3 * best + 2]],
    vec: [-NRM[3 * best], -NRM[3 * best + 1], -NRM[3 * best + 2]],
    magnitude: impulse,
    param: speed,
  };
}

const GUMMY = waveSpeeds(80e3, 0.4, 1000);
const E = 0.025;

// ---------------------------------------------------------------- closed form
test("wave speeds of the presets: 3 to 12 m/s, alpha/beta = sqrt(6) at nu 0.4", () => {
  const b = [0, 1, 2, 3].map((i) => waveSpeeds(SKIN_WAVE_MATERIALS[i].E, 0.4, 1000).beta);
  assert.ok(Math.abs(b[0] - 2.988) < 0.01 && Math.abs(b[3] - 11.95) < 0.01, `beta ${b}`);
  assert.ok(Math.abs(GUMMY.beta - 5.345) < 0.01);
  assert.ok(Math.abs(GUMMY.alpha / GUMMY.beta - Math.sqrt(6)) < 1e-12);
});

test("dW/dr (our derivation) matches a finite difference of W", () => {
  for (const r of [0.003, 0.02, 0.1, 0.3]) {
    for (const c of [-0.2, -0.01, 0, 0.05, 0.4]) {
      const h = 1e-6;
      const fd = (kelvinW(r + h, r + h + c, E) - kelvinW(r - h, r - h + c, E)) / (2 * h);
      const an = kelvinWdr(r, r + c, E);
      assert.ok(Math.abs(fd - an) < 1e-5 * (1 + Math.abs(an)), `r ${r} c ${c}: ${fd} vs ${an}`);
    }
  }
});

test("time integral of the impulse Kelvinlet equals the static regularised Kelvinlet", () => {
  // Independent check of eqs. (8) and (9): Dynamic Kelvinlets section 4.2 says
  // the push response converges to the elastostatic Kelvinlet of 2017.
  const { alpha, beta } = GUMMY;
  const ab = new Float64Array(2);
  const st = new Float64Array(2);
  for (const r of [0.5 * E, E, 2 * E, 4 * E]) {
    const T = (r + 40 * E) / beta;
    const dt = E / (alpha * 200);
    let IA = 0, IB = 0;
    for (let t = dt / 2; t < T; t += dt) {
      kelvinletAB(r, t, alpha, beta, E, ab);
      IA += ab[0] * dt;
      IB += ab[1] * dt;
    }
    // Unit density: the shear modulus is beta^2.
    staticKelvinletAB(r, beta * beta, 0.4, E, st);
    const relA = Math.abs(IA - st[0]) / Math.abs(st[0]);
    const relB = Math.abs(IB * r * r - st[1] * r * r) / Math.abs(st[0]);
    assert.ok(relA < 0.02, `r ${r}: A integral ${IA} vs static ${st[0]} (${relA})`);
    assert.ok(relB < 0.02, `r ${r}: B r^2 integral ${IB * r * r} vs ${st[1] * r * r}`);
  }
});

test("limit at the centre (eq. 10) joins the general form", () => {
  const ab = new Float64Array(2);
  const { alpha, beta } = GUMMY;
  for (const t of [0.001, 0.005, 0.02]) {
    kelvinletAB(0.05 * E * 0.999, t, alpha, beta, E, ab);
    const lim = ab[0];
    kelvinletAB(0.05 * E * 1.001, t, alpha, beta, E, ab);
    assert.ok(Math.abs(ab[0] - lim) < 0.01 * Math.abs(lim), `t ${t}: ${ab[0]} vs ${lim}`);
  }
});

test("front: the S peak reaches r at r / beta, the P front at r / alpha, within one frame", () => {
  const ab = new Float64Array(2);
  for (const id of [0, 1, 2, 3]) {
    const { alpha, beta } = waveSpeeds(SKIN_WAVE_MATERIALS[id].E, 0.4, 1000);
    for (const r of [0.05, 0.1, 0.2, 0.35]) {
      // Transverse (f perpendicular to r): u = A f. Peak time.
      let pk = 0, tp = 0;
      // Longitudinal (f along r): u = (A + B r^2) f. First time at 10 % of its peak.
      const series = [];
      const dt = 1e-4;
      for (let t = dt; t < r / beta + 0.1; t += dt) {
        kelvinletAB(r, t, alpha, beta, E, ab);
        if (Math.abs(ab[0]) > pk) { pk = Math.abs(ab[0]); tp = t; }
        series.push([t, Math.abs(ab[0] + ab[1] * r * r)]);
      }
      assert.ok(Math.abs(tp - r / beta) < FRAME, `${id} r ${r}: S peak at ${tp}, r/beta ${r / beta}`);
      const lpk = Math.max(...series.map((s) => s[1]));
      const first = series.find((s) => s[1] > 0.1 * lpk)[0];
      assert.ok(Math.abs(first - r / alpha) < FRAME, `${id} r ${r}: P front at ${first}, r/alpha ${r / alpha}`);
    }
  }
});

test("amplitude: the S-wave peak falls as 1 / r in the far field", () => {
  // Far field of eq. (4b): the S term is delta(r - beta t) / (4 pi beta^2 r), so the
  // peak goes as 1 / r. The near-field term (t / r^2 between the fronts) adds a
  // 1 / r^2 part, so the local slope tends to -1 as r grows.
  const ab = new Float64Array(2);
  const { alpha, beta } = GUMMY;
  const peak = (r) => {
    let pk = 0;
    for (let t = (r - 3 * E) / beta; t < (r + 3 * E) / beta; t += 2e-5) {
      kelvinletAB(r, t, alpha, beta, E, ab);
      pk = Math.max(pk, Math.abs(ab[0]));
    }
    return pk;
  };
  const slope = (r1, r2) => Math.log(peak(r2) / peak(r1)) / Math.log(r2 / r1);
  const sNear = slope(0.1, 0.2);
  const sFar = slope(0.25, 0.4);
  console.log(`# S peak slope d log u / d log r: ${sNear.toFixed(3)} (0.1 to 0.2 m), ${sFar.toFixed(3)} (0.25 to 0.4 m)`);
  assert.ok(Math.abs(sFar + 1) < 0.08, `far slope ${sFar}`);
  assert.ok(Math.abs(sNear + 1) < 0.15, `near slope ${sNear}`);
  assert.ok(sFar > sNear - 1e-9 || Math.abs(sFar + 1) < Math.abs(sNear + 1), "slope moves toward -1");
});

// ---------------------------------------------------------------- the pool
function makeWaves(opts = {}) {
  const sw = new SkinWaves(NV, { enabled: true, ...opts });
  sw.setSurface(NV, TRIS, NT);
  return sw;
}

test("bounds hold on Boop's mesh for any impulse, no NaN", () => {
  for (const preset of [0, 1, 2, 3]) {
    for (const mode of ["chord", "hybrid"]) {
      const sw = makeWaves({ gain: 1, distanceMode: mode, maxWaves: 8 });
      sw.setPreset(preset);
      for (let k = 0; k < 8; k++) {
        const ev = floorHit(k === 0 ? 1e4 : 5 + 40 * k, 4);
        // Spread the centres over the surface.
        const v = TRIS[(k * 997) % TRIS.length];
        ev.pos = [POS[3 * v], POS[3 * v + 1], POS[3 * v + 2]];
        ev.vec = [-NRM[3 * v], -NRM[3 * v + 1], -NRM[3 * v + 2]];
        ev.b = 0x10000000 + k;
        assert.ok(sw.addImpact(ev, 0.002 * k, POS));
      }
      let maxM = 0, minN = 0;
      for (let t = 0; t < 0.25; t += 0.002) {
        const d = sw.update(t, NRM);
        for (let i = 0; i < NV; i++) {
          const x = d[3 * i], y = d[3 * i + 1], z = d[3 * i + 2];
          assert.ok(Number.isFinite(x + y + z));
          maxM = Math.max(maxM, Math.hypot(x, y, z));
          minN = Math.min(minN, x * NRM[3 * i] + y * NRM[3 * i + 1] + z * NRM[3 * i + 2]);
        }
      }
      assert.ok(maxM <= sw.opts.maxDisp, `${preset} ${mode}: max ${maxM}`);
      assert.ok(minN >= -sw.opts.maxInward - 1e-9, `${preset} ${mode}: inward ${minN}`);
      assert.ok(maxM > 0.5 * sw.opts.maxDisp, "a heavy hit reaches the bound");
    }
  }
});

test("bad events are rejected and leave no NaN", () => {
  const sw = makeWaves();
  const bad = [
    { ...floorHit(), magnitude: NaN },
    { ...floorHit(), magnitude: Infinity },
    { ...floorHit(), pos: [NaN, 0, 0] },
    { ...floorHit(), vec: [0, 0, 0] },
    { ...floorHit(), vec: [Infinity, 0, 0] },
    null,
  ];
  for (const ev of bad) assert.equal(sw.addImpact(ev, 0, POS), false);
  assert.equal(sw.addImpact(floorHit(), NaN, POS), false);
  const d = sw.update(0.01, NRM);
  assert.ok(d.every((x) => x === 0));
  assert.equal(sw.update(NaN, NRM).every((x) => x === 0), true);
});

test("gating: resting contact (low speed) and repeats within the refractory time start no wave", () => {
  const sw = makeWaves();
  assert.equal(sw.addImpact(floorHit(0.94, 0.0), 0, POS), false, "resting contact");
  assert.equal(sw.addImpact(floorHit(0.01, 3), 0, POS), false, "small impulse");
  assert.equal(sw.addImpact(floorHit(5, 3), 0, POS), true);
  assert.equal(sw.addImpact(floorHit(5, 3), 0.05, POS), false, "same pair, 50 ms");
  assert.equal(sw.addImpact(floorHit(5, 3), 0.1, POS), true, "same pair, 100 ms");
  const off = new SkinWaves(NV); // enabled: false by default
  off.setSurface(NV, TRIS, NT);
  assert.equal(off.addImpact(floorHit(), 0, POS), false, "off by default");
});

test("pool: a full pool replaces the oldest wave; a wave ends after it crosses the body", () => {
  const sw = makeWaves({ maxWaves: 2 });
  const e1 = floorHit(); e1.b = 1;
  const e2 = floorHit(); e2.b = 2;
  const e3 = floorHit(); e3.b = 3;
  sw.addImpact(e1, 0.0, POS);
  sw.addImpact(e2, 0.01, POS);
  sw.addImpact(e3, 0.02, POS);
  assert.deepEqual([...sw.t0], [0.02, 0.01]);
  const life = (Math.max(...sw.dMax) + 4 * E) / sw.beta;
  sw.update(0.02 + life + 0.001, NRM);
  assert.equal(sw.stats.active, 0);
  assert.ok(life < 0.2, `Gummy wave life ${life} s`);
});

test("complementary projection: the mean (translation) part is removed", () => {
  const sw = makeWaves({ complementary: "translation", maxDisp: 10, maxInward: 10 });
  sw.addImpact(floorHit(), 0, POS);
  const d = sw.update(0.02, null);
  let mx = 0, my = 0, mz = 0, n = 0, mag = 0;
  for (let i = 0; i < NV; i++) {
    if (!sw.surfaceMask[i]) continue;
    n++;
    mx += d[3 * i]; my += d[3 * i + 1]; mz += d[3 * i + 2];
    mag = Math.max(mag, Math.hypot(d[3 * i], d[3 * i + 1], d[3 * i + 2]));
  }
  // tanh saturation with a 10 m bound is linear to 1e-6 at these sizes.
  assert.ok(Math.hypot(mx, my, mz) / n < 1e-4 * mag, `mean ${mx / n} ${my / n} ${mz / n}`);
});

test("complementary projection: the affine part is removed", () => {
  const sw = makeWaves({ complementary: "affine", maxDisp: 10, maxInward: 10 });
  sw.addImpact(floorHit(), 0, POS);
  const d = sw.update(0.03, null);
  // Residual moments sum u q^T must vanish.
  let cx = 0, cy = 0, cz = 0, n = 0;
  for (let i = 0; i < NV; i++) if (sw.surfaceMask[i]) { cx += POS[3 * i]; cy += POS[3 * i + 1]; cz += POS[3 * i + 2]; n++; }
  cx /= n; cy /= n; cz /= n;
  const M = new Array(9).fill(0);
  let mag = 0;
  for (let i = 0; i < NV; i++) {
    if (!sw.surfaceMask[i]) continue;
    const q = [POS[3 * i] - cx, POS[3 * i + 1] - cy, POS[3 * i + 2] - cz];
    for (let a = 0; a < 3; a++) for (let b = 0; b < 3; b++) M[3 * a + b] += d[3 * i + a] * q[b];
    mag = Math.max(mag, Math.hypot(d[3 * i], d[3 * i + 1], d[3 * i + 2]));
  }
  for (const m of M) assert.ok(Math.abs(m) / n < 1e-4 * mag * 0.4, `moment ${m / n}`);
});

test("hybrid distance stays between the chord and the surface path", () => {
  const sw = makeWaves({ distanceMode: "hybrid" });
  const ev = floorHit();
  sw.addImpact(ev, 0, POS);
  let raised = 0;
  for (let i = 0; i < NV; i++) {
    const d = sw.dist[i];
    if (d < 0) continue;
    const c = Math.hypot(POS[3 * i] - ev.pos[0], POS[3 * i + 1] - ev.pos[1], POS[3 * i + 2] - ev.pos[2]);
    assert.ok(d >= c * (1 - 1e-5), `vertex ${i}: ${d} < chord ${c}`);
    if (d > c * 1.05) raised++;
  }
  // Report only: how many skin vertices the gap rule moved.
  console.log(`# hybrid: ${raised} of ${sw.surfaceMask.reduce((a, b) => a + b, 0)} skin vertices raised above the chord by > 5 %`);
});

// ---------------------------------------------------------------- float32 shader form
const f = Math.fround;
function W32(r, s, e) {
  const se2 = f(f(s * s) + f(e * e));
  const se = f(Math.sqrt(se2));
  return f(f(f(f(f(2 * f(s * s)) + f(e * e)) - f(3 * f(r * s))) / se) + f(f(f(r * s) * f(s * s)) / f(se2 * se)));
}
function Wdr32(r, s, e) {
  const e2 = f(e * e), s2 = f(s * s), se2 = f(s2 + e2), se = f(Math.sqrt(se2));
  const se3 = f(se2 * se), se5 = f(se3 * se2);
  let v = f(f(-3 * s) / se);
  v = f(v + f(f(s2 * s) / se3));
  v = f(v + f(f(f(4 * s) - f(3 * r)) / se));
  v = f(v - f(f(f(f(f(2 * s2) + e2) - f(3 * f(r * s))) * s) / se3));
  v = f(v + f(f(3 * f(r * s2)) / se3));
  v = f(v - f(f(3 * f(f(r * s2) * s2)) / se5));
  return v;
}
function AB32(r, t, a, b, e) {
  r = f(r); t = f(t); a = f(a); b = f(b); e = f(e);
  if (r < 0.25 * e) {
    const ae = f(Math.sqrt(f(f(a * a) * f(t * t)) + f(e * e)));
    const be = f(Math.sqrt(f(f(b * b) * f(t * t)) + f(e * e)));
    const ae7 = f(ae ** 7), be7 = f(be ** 7);
    return [f(f(f(5 * t) * f(e ** 4)) / f(8 * Math.PI) * f(f(1 / ae7) + f(2 / be7))), 0];
  }
  const r3 = f(f(r * r) * r);
  const ka = f(1 / f(f(16 * Math.PI) * f(a * r3)));
  const kb = f(1 / f(f(16 * Math.PI) * f(b * r3)));
  const Ua = f(f(W32(r, f(r + f(a * t)), e) - W32(r, f(r - f(a * t)), e)) * ka);
  const dUa = f(f(f(Wdr32(r, f(r + f(a * t)), e) - Wdr32(r, f(r - f(a * t)), e)) * ka) - f(f(3 * Ua) / r));
  const Ub = f(f(W32(r, f(r + f(b * t)), e) - W32(r, f(r - f(b * t)), e)) * kb);
  const dUb = f(f(f(Wdr32(r, f(r + f(b * t)), e) - Wdr32(r, f(r - f(b * t)), e)) * kb) - f(f(3 * Ub) / r));
  return [f(f(Ua + f(2 * Ub)) + f(r * dUb)), f(f(dUa - dUb) / r)];
}

test("float32 (shader) form: error under 2 % of the local peak from 0.25 e to 0.4 m", () => {
  const { alpha, beta } = GUMMY;
  const ab = new Float64Array(2);
  let worst = 0, worstAt = null;
  for (let r = 0.25 * E; r < 0.4; r *= 1.15) {
    let pk = 0;
    const pts = [];
    for (let t = 1e-4; t < (r + 4 * E) / beta; t += 1e-4) {
      kelvinletAB(r, t, alpha, beta, E, ab);
      const u64 = Math.abs(ab[0]) + Math.abs(ab[1]) * r * r;
      pk = Math.max(pk, u64);
      pts.push([t, ab[0], ab[1]]);
    }
    for (const [t, A, B] of pts) {
      const [A32, B32] = AB32(r, t, alpha, beta, E);
      const err = Math.abs(A32 - A) + Math.abs(B32 - B) * r * r;
      if (err / pk > worst) { worst = err / pk; worstAt = [r, t]; }
    }
  }
  console.log(`# float32 worst relative error ${(worst * 100).toFixed(3)} % at r ${worstAt?.[0].toFixed(4)} m, t ${worstAt?.[1].toFixed(4)} s`);
  assert.ok(worst < 0.02, `float32 worst ${worst} at ${worstAt}`);
});

// ---------------------------------------------------------------- cost
test("cost on Boop (3,004 vertices, 3,052 surface triangles): measured", () => {
  const nowMs = () => Number(process.hrtime.bigint()) / 1e6;
  const results = {};
  for (const [label, waves, preset] of [["1 wave, Gummy", 1, 1], ["1 wave, Jelly", 1, 0], ["8 waves, Jelly", 8, 0]]) {
    const sw = makeWaves({ maxWaves: 8 });
    sw.setPreset(preset);
    const frames = [];
    for (let rep = 0; rep < 10; rep++) {
      sw.clear();
      for (let k = 0; k < waves; k++) {
        const ev = floorHit(17, 3);
        const v = TRIS[(k * 997) % TRIS.length];
        ev.pos = [POS[3 * v], POS[3 * v + 1], POS[3 * v + 2]];
        ev.b = 0x10000000 + k;
        sw.addImpact(ev, 0, POS);
      }
      for (let t = FRAME / 2; sw.active.some((x) => x); t += FRAME / 4) {
        // Best of 5 calls at the same time: the cost on a quiet core. This PC
        // shares its cores with other jobs, so a single call can be preempted.
        let best = Infinity;
        for (let k = 0; k < 5; k++) {
          const t0 = nowMs();
          sw.update(t, NRM);
          best = Math.min(best, nowMs() - t0);
        }
        frames.push(best);
      }
    }
    frames.sort((a, b) => a - b);
    const mean = frames.reduce((a, b) => a + b, 0) / frames.length;
    results[label] = { mean, median: frames[frames.length >> 1], p99: frames[Math.floor(frames.length * 0.99)], max: frames[frames.length - 1], n: frames.length };
    console.log(`# ${label}: best-of-5 per frame: mean ${mean.toFixed(4)} ms, median ${results[label].median.toFixed(4)} ms, p99 ${results[label].p99.toFixed(4)} ms, max ${results[label].max.toFixed(4)} ms over ${frames.length} frames`);
  }
  // Spawn cost (chord and hybrid).
  for (const mode of ["chord", "hybrid"]) {
    const sw = makeWaves({ distanceMode: mode, refractory: 0 });
    const ts = [];
    for (let k = 0; k < 40; k++) {
      const ev = floorHit(); ev.b = k;
      const t0 = nowMs();
      sw.addImpact(ev, k, POS);
      ts.push(nowMs() - t0);
    }
    ts.sort((a, b) => a - b);
    console.log(`# spawn ${mode}: median ${ts[20].toFixed(4)} ms`);
  }
  assert.ok(results["1 wave, Gummy"].mean < 0.3, "budget: one wave under 0.3 ms a frame");
});
