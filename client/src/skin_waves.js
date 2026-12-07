/**
 * Skin waves: closed-form elastic wavefronts on Boop's skin, started by the
 * solver's real impact events (research card 01, Dynamic Kelvinlets).
 *
 * Source of the math: de Goes and James, "Dynamic Kelvinlets: Secondary
 * Motions based on Fundamental Solutions of Elastodynamics", ACM Trans.
 * Graph. 37(4), Article 81, 2018. This file uses only the published
 * equations (8) to (10) of that paper, the impulse dynamic Kelvinlet:
 *
 *   u(r, t) = [A(r, t) I + B(r, t) r r^T] f                          (9a)
 *   A = U_a + 2 U_b + r dU_b/dr                                       (9b)
 *   B = (dU_a/dr - dU_b/dr) / r                                       (9c)
 *   U_g(r, t) = [W(r, r + g t) - W(r, r - g t)] / (16 pi g r^3)       (8a)
 *   W(r, s) = (2 s^2 + e^2 - 3 r s) / s_e + r s^3 / s_e^3             (8b)
 *   s_e = sqrt(s^2 + e^2)
 *   lim r->0 u = 5 t e^4 / (8 pi) [1/(a t)_e^7 + 2/(b t)_e^7] f       (10)
 *
 * with a the P-wave speed and b the S-wave speed. The paper sets the mass
 * density to 1. For a real density rho, f is the impulse (N s) divided by
 * rho. The derivative dW/dr below is our own derivation (tested against a
 * finite difference). No code from any other project is used.
 *
 * What this module adds (our design, not the paper's):
 * - The speeds come from the preset's E, Poisson ratio and density.
 * - The load is the real impulse of a protocol v1 `impact` event.
 * - Each wave is anchored to the vertices at the moment of the impact
 *   (a material frame), and is limited to the hit body and piece.
 * - A complementary projection removes the part of the wave that the solver
 *   already carries (mean, or mean plus linear part), after Complementary
 *   Dynamics (card 12).
 * - Hard bounds: |u| below `maxDisp` (smooth saturation), and the inward
 *   normal part never deeper than `maxInward`.
 * - Waves run on sim time, so slow motion slows the wavefront.
 *
 * Pure, DOM-free ES module. Off by default (`enabled: false`).
 */

export const SKIN_WAVES_VERSION = 1;

/** Preset materials (docs/M0_BENCHMARKS.md, section 9). */
export const SKIN_WAVE_MATERIALS = Object.freeze({
  0: Object.freeze({ name: "Jelly", E: 25e3, nu: 0.4, rho: 1000 }),
  1: Object.freeze({ name: "Gummy", E: 80e3, nu: 0.4, rho: 1000 }),
  2: Object.freeze({ name: "Rubber", E: 200e3, nu: 0.4, rho: 1000 }),
  3: Object.freeze({ name: "Dough", E: 400e3, nu: 0.4, rho: 1000 }),
});

export const SKIN_WAVES_DEFAULTS = Object.freeze({
  enabled: false,
  maxWaves: 8,
  /** Regularisation radius e (m): the size of the contact patch. */
  epsilon: 0.025,
  /**
   * Share of the infinite-medium amplitude that is drawn. The solver already
   * carries the low-frequency, whole-body part of the response. A tuning
   * value, not a physical constant.
   */
  gain: 0.12,
  /** Bound on |u| for each vertex (m). Sub-centimetre. */
  maxDisp: 0.006,
  /** Bound on the inward normal displacement (m). */
  maxInward: 0.002,
  /** Smallest impulse (N s) and relative speed (m/s) that start a wave. */
  minImpulse: 0.05,
  minSpeed: 0.3,
  /** One wave per contact pair within this sim time (s). */
  refractory: 0.08,
  /** A wave is evaluated only in the shell b t - k e < r < a t + k e. */
  cullK: 4,
  /** Longest life of a wave (s of sim time). */
  maxLife: 1.0,
  /** "chord" (straight line) or "hybrid" (chord, raised where the surface path shows a gap). */
  distanceMode: "chord",
  /** "none", "translation" or "affine". */
  complementary: "affine",
});

const FOUR_PI = 4 * Math.PI;
const SIXTEEN_PI = 16 * Math.PI;

/**
 * Wave speeds of a linear isotropic material.
 * @param {number} E Young's modulus (Pa)
 * @param {number} nu Poisson ratio, [0, 0.5)
 * @param {number} rho density (kg/m^3)
 */
export function waveSpeeds(E, nu, rho) {
  const mu = E / (2 * (1 + nu));
  const beta = Math.sqrt(mu / rho);
  const alpha = beta * Math.sqrt(1 + 1 / (1 - 2 * nu));
  return { mu, beta, alpha };
}

/** W(r, s) of the paper, eq. (8b). */
export function kelvinW(r, s, e) {
  const se2 = s * s + e * e;
  const se = Math.sqrt(se2);
  return (2 * s * s + e * e - 3 * r * s) / se + (r * s * s * s) / (se2 * se);
}

/**
 * Total derivative d/dr of W(r, r + c) for a constant c: dW/dr + dW/ds.
 * Our derivation from eq. (8b).
 */
export function kelvinWdr(r, s, e) {
  const e2 = e * e;
  const se2 = s * s + e2;
  const se = Math.sqrt(se2);
  const se3 = se2 * se;
  const se5 = se3 * se2;
  const s2 = s * s;
  const wr = (-3 * s) / se + (s2 * s) / se3;
  const ws =
    (4 * s - 3 * r) / se -
    ((2 * s2 + e2 - 3 * r * s) * s) / se3 +
    (3 * r * s2) / se3 -
    (3 * r * s2 * s2) / se5;
  return wr + ws;
}

/**
 * Coefficients of the impulse dynamic Kelvinlet for unit density.
 * Writes out[0] = A, out[1] = B. u = (A f + B (r.f) r) with f = impulse / rho.
 * @param {number} r distance (m), >= 0
 * @param {number} t time since the impulse (s)
 * @param {number} alpha P-wave speed (m/s)
 * @param {number} beta S-wave speed (m/s)
 * @param {number} e regularisation radius (m)
 * @param {Float64Array | number[]} out
 */
export function kelvinletAB(r, t, alpha, beta, e, out) {
  if (!(t > 0) || !(r >= 0)) {
    out[0] = 0;
    out[1] = 0;
    return out;
  }
  if (r < 0.05 * e) {
    // eq. (10): the limit at the load centre.
    const at = alpha * t;
    const bt = beta * t;
    const ae = Math.sqrt(at * at + e * e);
    const be = Math.sqrt(bt * bt + e * e);
    const ae7 = ae * ae * ae * ae * ae * ae * ae;
    const be7 = be * be * be * be * be * be * be;
    const e4 = e * e * e * e;
    out[0] = ((5 * t * e4) / (8 * Math.PI)) * (1 / ae7 + 2 / be7);
    out[1] = 0;
    return out;
  }
  const r3 = r * r * r;
  // U and dU/dr for the P-wave (alpha).
  let s1 = r + alpha * t;
  let s2 = r - alpha * t;
  let g = kelvinW(r, s1, e) - kelvinW(r, s2, e);
  let gd = kelvinWdr(r, s1, e) - kelvinWdr(r, s2, e);
  let k = 1 / (SIXTEEN_PI * alpha * r3);
  const Ua = g * k;
  const dUa = gd * k - (3 * Ua) / r;
  // U and dU/dr for the S-wave (beta).
  s1 = r + beta * t;
  s2 = r - beta * t;
  g = kelvinW(r, s1, e) - kelvinW(r, s2, e);
  gd = kelvinWdr(r, s1, e) - kelvinWdr(r, s2, e);
  k = 1 / (SIXTEEN_PI * beta * r3);
  const Ub = g * k;
  const dUb = gd * k - (3 * Ub) / r;
  out[0] = Ua + 2 * Ub + r * dUb;
  out[1] = (dUa - dUb) / r;
  return out;
}

/**
 * The regularised elastostatic Kelvinlet of de Goes and James 2017 (unit
 * density, shear modulus mu = beta^2). The time integral of the impulse
 * dynamic Kelvinlet tends to it (Dynamic Kelvinlets, section 4.2). Used by
 * the tests as an independent check. Writes out[0] = A, out[1] = B.
 */
export function staticKelvinletAB(r, mu, nu, e, out) {
  const a = 1 / (FOUR_PI * mu);
  const b = a / (4 * (1 - nu));
  const re = Math.sqrt(r * r + e * e);
  const re3 = re * re * re;
  out[0] = (a - b) / re + (a * e * e) / (2 * re3);
  out[1] = b / re3;
  return out;
}

function clampNum(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

/**
 * Pool of active impact waves and their evaluation on the skin.
 */
export class SkinWaves {
  /**
   * @param {number} maxVerts
   * @param {Partial<typeof SKIN_WAVES_DEFAULTS>} [opts]
   */
  constructor(maxVerts, opts = {}) {
    this.opts = { ...SKIN_WAVES_DEFAULTS, ...opts };
    this.maxVerts = Math.max(1, maxVerts | 0);
    const W = Math.max(1, this.opts.maxWaves | 0);
    this.maxWaves = W;
    const n = this.maxVerts;

    // Wave records (struct of arrays).
    this.active = new Uint8Array(W);
    this.t0 = new Float64Array(W);
    this.cx = new Float64Array(W * 3);
    this.fx = new Float64Array(W * 3); // impulse / rho, times gain
    this.eps = new Float64Array(W);
    this.dMax = new Float64Array(W);
    this.body = new Int32Array(W);
    this.piece = new Int32Array(W);
    this.pairA = new Uint32Array(W);
    this.pairB = new Uint32Array(W);
    // Material-frame offsets r = x - c at the moment of impact, and distances.
    this.rel = new Float32Array(W * n * 3);
    this.dist = new Float32Array(W * n);

    /** Output: displacement per vertex (m). */
    this.disp = new Float32Array(n * 3);
    this._ab = new Float64Array(2);

    // Surface data.
    this.nVerts = 0;
    this.surfaceMask = null; // Uint8Array or null (all)
    this.adjStart = null;
    this.adjList = null;
    this.adjLen = null;
    this._dij = null;
    this._heap = null;
    this._heapPos = null;

    this.alpha = 0;
    this.beta = 0;
    this.setPreset(1);

    this.stats = { active: 0, evaluated: 0, spawned: 0, rejected: 0, lastMs: 0 };
  }

  /** @param {number} id preset id 0..3 */
  setPreset(id) {
    const m = SKIN_WAVE_MATERIALS[id] || SKIN_WAVE_MATERIALS[1];
    this.setMaterial(m.E, m.nu, m.rho);
  }

  setMaterial(E, nu, rho) {
    const s = waveSpeeds(E, clampNum(nu, 0, 0.49), rho);
    this.alpha = s.alpha;
    this.beta = s.beta;
    this.rho = rho;
    this.nu = nu;
  }

  /**
   * Give the surface: the vertex count, and optionally the triangle indices
   * (Uint32Array, 3 per triangle). The triangles set the surface mask, and
   * the surface graph of the "hybrid" distance.
   */
  setSurface(nVerts, triangles = null, nTris = 0) {
    this.nVerts = Math.min(nVerts | 0, this.maxVerts);
    this.clear();
    if (!triangles) {
      this.surfaceMask = null;
      this.adjStart = null;
      return;
    }
    const n = this.nVerts;
    const T = nTris > 0 ? nTris : (triangles.length / 3) | 0;
    const mask = new Uint8Array(n);
    const deg = new Uint32Array(n + 1);
    for (let i = 0; i < T * 3; i++) {
      const v = triangles[i];
      if (v < n) mask[v] = 1;
    }
    for (let t = 0; t < T; t++) {
      const a = triangles[3 * t], b = triangles[3 * t + 1], c = triangles[3 * t + 2];
      if (a >= n || b >= n || c >= n) continue;
      deg[a] += 2; deg[b] += 2; deg[c] += 2;
    }
    const start = new Uint32Array(n + 1);
    for (let i = 0; i < n; i++) start[i + 1] = start[i] + deg[i];
    const fill = start.slice(0, n);
    const list = new Uint32Array(start[n]);
    for (let t = 0; t < T; t++) {
      const a = triangles[3 * t], b = triangles[3 * t + 1], c = triangles[3 * t + 2];
      if (a >= n || b >= n || c >= n) continue;
      list[fill[a]++] = b; list[fill[a]++] = c;
      list[fill[b]++] = a; list[fill[b]++] = c;
      list[fill[c]++] = a; list[fill[c]++] = b;
    }
    this.surfaceMask = mask;
    this.adjStart = start;
    this.adjList = list;
    this._dij = new Float64Array(n);
    this._heap = new Int32Array(n);
    this._heapPos = new Int32Array(n);
  }

  clear() {
    this.active.fill(0);
    this.disp.fill(0);
  }

  /**
   * Start a wave from a protocol v1 impact event.
   * @param {{pos: ArrayLike<number>, vec: ArrayLike<number>, magnitude: number,
   *   param?: number, a?: number, b?: number, body?: number}} ev
   * @param {number} simTime sim time of the snapshot that carried the event (s)
   * @param {Float32Array} positions vertex positions at that time (3 per vertex)
   * @param {Uint8Array} [vertexBody] body id per vertex
   * @param {Uint16Array} [vertexPiece] piece id per vertex
   * @returns {boolean} true when a wave started
   */
  addImpact(ev, simTime, positions, vertexBody = null, vertexPiece = null) {
    const o = this.opts;
    const n = this.nVerts;
    const imp = Number(ev?.magnitude);
    const spd = Number(ev?.param ?? Infinity);
    if (!o.enabled || n === 0 || !Number.isFinite(imp) || !Number.isFinite(simTime)) {
      this.stats.rejected++;
      return false;
    }
    if (imp < o.minImpulse || !(spd >= o.minSpeed)) {
      this.stats.rejected++;
      return false;
    }
    const px = Number(ev.pos?.[0]), py = Number(ev.pos?.[1]), pz = Number(ev.pos?.[2]);
    let nx = Number(ev.vec?.[0]), ny = Number(ev.vec?.[1]), nz = Number(ev.vec?.[2]);
    const nl = Math.hypot(nx, ny, nz);
    if (!Number.isFinite(px + py + pz) || !(nl > 1e-6) || !Number.isFinite(nl)) {
      this.stats.rejected++;
      return false;
    }
    nx /= nl; ny /= nl; nz /= nl;

    // Party code of the soft party: 0x30000000 | body << 16 | piece.
    const aParty = Number(ev.a ?? 0) >>> 0;
    const hasParty = (aParty & 0xf0000000) >>> 0 === 0x30000000;
    const body = hasParty ? (aParty >>> 16) & 0x0fff : Number.isInteger(ev.body) ? ev.body : -1;
    const piece = hasParty ? aParty & 0xffff : -1;
    const bParty = Number(ev.b ?? 0) >>> 0;

    // Refractory: one wave per pair within the window.
    let free = -1;
    let oldest = -1;
    for (let w = 0; w < this.maxWaves; w++) {
      if (this.active[w]) {
        if (this.pairA[w] === aParty && this.pairB[w] === bParty && Math.abs(simTime - this.t0[w]) < o.refractory) {
          this.stats.rejected++;
          return false;
        }
        if (oldest < 0 || this.t0[w] < this.t0[oldest]) oldest = w;
      } else if (free < 0) {
        free = w;
      }
    }
    // A full pool replaces its oldest wave.
    const slot = free >= 0 ? free : oldest;

    const w = slot;
    const e = Math.max(1e-4, o.epsilon);
    const scale = (o.gain * imp) / this.rho;
    this.active[w] = 1;
    this.t0[w] = simTime;
    this.cx[3 * w] = px; this.cx[3 * w + 1] = py; this.cx[3 * w + 2] = pz;
    this.fx[3 * w] = nx * scale; this.fx[3 * w + 1] = ny * scale; this.fx[3 * w + 2] = nz * scale;
    this.eps[w] = e;
    this.body[w] = body;
    this.piece[w] = piece;
    this.pairA[w] = aParty;
    this.pairB[w] = bParty;

    // Material-frame offsets and distances.
    const base = w * this.maxVerts;
    const rel = this.rel;
    const dist = this.dist;
    let dMax = 0;
    let nearest = -1;
    let nearestD = Infinity;
    for (let i = 0; i < n; i++) {
      const j = (base + i) * 3;
      const sameBody =
        (body < 0 || !vertexBody || vertexBody[i] === body) &&
        (piece < 0 || !vertexPiece || vertexPiece[i] === piece);
      if (!sameBody || (this.surfaceMask && !this.surfaceMask[i])) {
        dist[base + i] = -1;
        continue;
      }
      const rx = positions[3 * i] - px;
      const ry = positions[3 * i + 1] - py;
      const rz = positions[3 * i + 2] - pz;
      const d = Math.sqrt(rx * rx + ry * ry + rz * rz);
      rel[j] = rx; rel[j + 1] = ry; rel[j + 2] = rz;
      dist[base + i] = d;
      if (d > dMax) dMax = d;
      if (d < nearestD) { nearestD = d; nearest = i; }
    }
    if (o.distanceMode === "hybrid" && this.adjStart && nearest >= 0) {
      dMax = this._applyHybrid(base, nearest, nearestD, positions);
    }
    this.dMax[w] = dMax;
    this.stats.spawned++;
    return true;
  }

  /**
   * Hybrid distance: d = max(chord, (2/pi) * surface path). For a convex
   * body the surface path is at most (pi/2) * chord (a sphere), so d stays
   * the chord. A larger path means air between the two points, for example
   * an arm and the torso: d grows toward the path. chord <= d <= path.
   * Our heuristic, not the paper's.
   */
  _applyHybrid(base, src, srcD, positions) {
    const n = this.nVerts;
    const D = this._dij;
    const heap = this._heap;
    const pos = this._heapPos;
    D.fill(Infinity);
    pos.fill(-1);
    let size = 0;
    const push = (v) => {
      let i = size++;
      heap[i] = v; pos[v] = i;
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (D[heap[p]] <= D[heap[i]]) break;
        const t = heap[p]; heap[p] = heap[i]; heap[i] = t;
        pos[heap[p]] = p; pos[heap[i]] = i; i = p;
      }
    };
    const up = (i) => {
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (D[heap[p]] <= D[heap[i]]) break;
        const t = heap[p]; heap[p] = heap[i]; heap[i] = t;
        pos[heap[p]] = p; pos[heap[i]] = i; i = p;
      }
    };
    const pop = () => {
      const top = heap[0];
      pos[top] = -2;
      size--;
      if (size > 0) {
        heap[0] = heap[size]; pos[heap[0]] = 0;
        let i = 0;
        for (;;) {
          const l = 2 * i + 1, r = l + 1;
          let m = i;
          if (l < size && D[heap[l]] < D[heap[m]]) m = l;
          if (r < size && D[heap[r]] < D[heap[m]]) m = r;
          if (m === i) break;
          const t = heap[m]; heap[m] = heap[i]; heap[i] = t;
          pos[heap[m]] = m; pos[heap[i]] = i; i = m;
        }
      }
      return top;
    };
    D[src] = srcD;
    push(src);
    const start = this.adjStart, list = this.adjList;
    while (size > 0) {
      const v = pop();
      const dv = D[v];
      for (let k = start[v]; k < start[v + 1]; k++) {
        const u = list[k];
        if (pos[u] === -2) continue;
        const dx = positions[3 * u] - positions[3 * v];
        const dy = positions[3 * u + 1] - positions[3 * v + 1];
        const dz = positions[3 * u + 2] - positions[3 * v + 2];
        const nd = dv + Math.sqrt(dx * dx + dy * dy + dz * dz);
        if (nd < D[u]) {
          D[u] = nd;
          if (pos[u] === -1) push(u); else up(pos[u]);
        }
      }
    }
    let dMax = 0;
    const dist = this.dist;
    const k = 2 / Math.PI;
    for (let i = 0; i < n; i++) {
      const c = dist[base + i];
      if (c < 0) continue;
      const g = D[i];
      const d = Number.isFinite(g) ? Math.max(c, k * g) : c;
      dist[base + i] = d;
      if (d > dMax) dMax = d;
    }
    return dMax;
  }

  /**
   * Evaluate all active waves at sim time `simTime` and write `this.disp`.
   * @param {number} simTime
   * @param {Float32Array} [normals] outward unit normals (3 per vertex), for the inward bound
   * @returns {Float32Array} this.disp
   */
  update(simTime, normals = null) {
    const o = this.opts;
    const n = this.nVerts;
    const disp = this.disp;
    disp.fill(0, 0, n * 3);
    let nActive = 0;
    let evaluated = 0;
    if (!o.enabled || n === 0 || !Number.isFinite(simTime)) {
      this.stats.active = 0;
      this.stats.evaluated = 0;
      return disp;
    }
    const alpha = this.alpha, beta = this.beta;
    const ab = this._ab;
    const K = o.cullK;
    const hybrid = o.distanceMode === "hybrid" && this.adjStart !== null;
    for (let w = 0; w < this.maxWaves; w++) {
      if (!this.active[w]) continue;
      const t = simTime - this.t0[w];
      const e = this.eps[w];
      if (t > o.maxLife || beta * t > this.dMax[w] + K * e) {
        this.active[w] = 0;
        continue;
      }
      if (!(t > 0)) {
        nActive++;
        continue;
      }
      nActive++;
      const rOut = alpha * t + K * e; // not reached yet beyond this
      const rIn = beta * t - K * e; // already passed inside this
      const fx = this.fx[3 * w], fy = this.fx[3 * w + 1], fz = this.fx[3 * w + 2];
      const base = w * this.maxVerts;
      const rel = this.rel, dist = this.dist;
      for (let i = 0; i < n; i++) {
        const d = dist[base + i];
        if (d < 0 || d > rOut || d < rIn) continue;
        const j = (base + i) * 3;
        let rx = rel[j], ry = rel[j + 1], rz = rel[j + 2];
        if (hybrid) {
          // Keep the direction of the chord, with the length of the hybrid distance.
          const c = Math.sqrt(rx * rx + ry * ry + rz * rz);
          if (c > 0) {
            const s = d / c;
            rx *= s; ry *= s; rz *= s;
          }
        }
        kelvinletAB(d, t, alpha, beta, e, ab);
        const A = ab[0];
        const Brf = ab[1] * (rx * fx + ry * fy + rz * fz);
        disp[3 * i] += A * fx + Brf * rx;
        disp[3 * i + 1] += A * fy + Brf * ry;
        disp[3 * i + 2] += A * fz + Brf * rz;
        evaluated++;
      }
    }
    this.stats.active = nActive;
    this.stats.evaluated = evaluated;
    if (evaluated === 0) return disp;

    if (o.complementary !== "none") this._projectComplement(o.complementary === "affine");
    this._applyBounds(normals);
    return disp;
  }

  /**
   * Remove the part of the displacement that the solver carries: the mean
   * (translation) or the best affine field u ~ m + L (x - x0) over the skin,
   * so that U^T u = 0 for that rig (Complementary Dynamics, J^T M u_c = 0
   * with uniform weights). The fit uses the rest offsets of the newest wave
   * as positions. Our adaptation.
   */
  _projectComplement(affine) {
    const n = this.nVerts;
    const disp = this.disp;
    const mask = this.surfaceMask;
    // Positions for the fit: offsets of any active wave plus its centre give
    // the impact-time positions; use the newest wave for one frame of reference.
    let wRef = -1;
    for (let w = 0; w < this.maxWaves; w++) {
      if (this.active[w] && (wRef < 0 || this.t0[w] > this.t0[wRef])) wRef = w;
    }
    let cnt = 0, mx = 0, my = 0, mz = 0;
    for (let i = 0; i < n; i++) {
      if (mask && !mask[i]) continue;
      cnt++;
      mx += disp[3 * i]; my += disp[3 * i + 1]; mz += disp[3 * i + 2];
    }
    if (cnt === 0) return;
    mx /= cnt; my /= cnt; mz /= cnt;
    if (!affine || wRef < 0) {
      for (let i = 0; i < n; i++) {
        if (mask && !mask[i]) continue;
        disp[3 * i] -= mx; disp[3 * i + 1] -= my; disp[3 * i + 2] -= mz;
      }
      return;
    }
    // Affine: positions p_i = c + rel_i of the reference wave (vertices of
    // other bodies have no offsets there: they get only the mean removed).
    const base = wRef * this.maxVerts;
    const rel = this.rel, dist = this.dist;
    let px0 = 0, py0 = 0, pz0 = 0, m = 0;
    for (let i = 0; i < n; i++) {
      if ((mask && !mask[i]) || dist[base + i] < 0) continue;
      const j = (base + i) * 3;
      px0 += rel[j]; py0 += rel[j + 1]; pz0 += rel[j + 2]; m++;
    }
    if (m < 4) return;
    px0 /= m; py0 /= m; pz0 /= m;
    // Normal equations: C = sum q q^T (3x3), R = sum (u - ubar) q^T (3x3).
    let c00 = 0, c01 = 0, c02 = 0, c11 = 0, c12 = 0, c22 = 0;
    let ux = 0, uy = 0, uz = 0;
    for (let i = 0; i < n; i++) {
      if ((mask && !mask[i]) || dist[base + i] < 0) continue;
      ux += disp[3 * i]; uy += disp[3 * i + 1]; uz += disp[3 * i + 2];
    }
    ux /= m; uy /= m; uz /= m;
    const R = [0, 0, 0, 0, 0, 0, 0, 0, 0];
    for (let i = 0; i < n; i++) {
      if ((mask && !mask[i]) || dist[base + i] < 0) continue;
      const j = (base + i) * 3;
      const qx = rel[j] - px0, qy = rel[j + 1] - py0, qz = rel[j + 2] - pz0;
      c00 += qx * qx; c01 += qx * qy; c02 += qx * qz;
      c11 += qy * qy; c12 += qy * qz; c22 += qz * qz;
      const vx = disp[3 * i] - ux, vy = disp[3 * i + 1] - uy, vz = disp[3 * i + 2] - uz;
      R[0] += vx * qx; R[1] += vx * qy; R[2] += vx * qz;
      R[3] += vy * qx; R[4] += vy * qy; R[5] += vy * qz;
      R[6] += vz * qx; R[7] += vz * qy; R[8] += vz * qz;
    }
    // Inverse of the symmetric C.
    const i00 = c11 * c22 - c12 * c12;
    const i01 = c02 * c12 - c01 * c22;
    const i02 = c01 * c12 - c02 * c11;
    const det = c00 * i00 + c01 * i01 + c02 * i02;
    if (!(Math.abs(det) > 1e-18)) return;
    const i11 = c00 * c22 - c02 * c02;
    const i12 = c01 * c02 - c00 * c12;
    const i22 = c00 * c11 - c01 * c01;
    const inv = [i00, i01, i02, i01, i11, i12, i02, i12, i22].map((v) => v / det);
    // L = R C^-1
    const L = new Array(9);
    for (let r = 0; r < 3; r++) {
      for (let c = 0; c < 3; c++) {
        L[3 * r + c] = R[3 * r] * inv[c] + R[3 * r + 1] * inv[3 + c] + R[3 * r + 2] * inv[6 + c];
      }
    }
    for (let i = 0; i < n; i++) {
      if (mask && !mask[i]) continue;
      if (dist[base + i] < 0) {
        disp[3 * i] -= mx; disp[3 * i + 1] -= my; disp[3 * i + 2] -= mz;
        continue;
      }
      const j = (base + i) * 3;
      const qx = rel[j] - px0, qy = rel[j + 1] - py0, qz = rel[j + 2] - pz0;
      disp[3 * i] -= ux + L[0] * qx + L[1] * qy + L[2] * qz;
      disp[3 * i + 1] -= uy + L[3] * qx + L[4] * qy + L[5] * qz;
      disp[3 * i + 2] -= uz + L[6] * qx + L[7] * qy + L[8] * qz;
    }
  }

  /** |u| <= maxDisp (smooth, tanh), then inward normal part >= -maxInward. */
  _applyBounds(normals) {
    const n = this.nVerts;
    const disp = this.disp;
    const M = this.opts.maxDisp;
    const I = this.opts.maxInward;
    const mask = this.surfaceMask;
    for (let i = 0; i < n; i++) {
      let x = disp[3 * i], y = disp[3 * i + 1], z = disp[3 * i + 2];
      if (mask && !mask[i]) {
        disp[3 * i] = 0; disp[3 * i + 1] = 0; disp[3 * i + 2] = 0;
        continue;
      }
      const m = Math.sqrt(x * x + y * y + z * z);
      if (!(m < Infinity)) {
        disp[3 * i] = 0; disp[3 * i + 1] = 0; disp[3 * i + 2] = 0;
        continue;
      }
      if (m > 1e-12) {
        const s = (M * Math.tanh(m / M)) / m;
        x *= s; y *= s; z *= s;
      }
      if (normals) {
        const nx = normals[3 * i], ny = normals[3 * i + 1], nz = normals[3 * i + 2];
        const nl2 = nx * nx + ny * ny + nz * nz;
        if (nl2 > 0.25 && nl2 < 4) {
          const inv = 1 / Math.sqrt(nl2);
          const un = (x * nx + y * ny + z * nz) * inv;
          if (un < -I) {
            const k = (-I - un) * inv;
            x += k * nx; y += k * ny; z += k * nz;
          }
        }
      }
      // Float32 storage: keep a small margin under the bounds.
      disp[3 * i] = x * 0.999999; disp[3 * i + 1] = y * 0.999999; disp[3 * i + 2] = z * 0.999999;
    }
  }
}

/** Largest number of waves of the vertex-shader form. */
export const SKIN_WAVES_GLSL_MAX = 8;

/**
 * Vertex-shader form (GLSL ES 3.0). Uniforms:
 *   uWaveC[i]   = vec4(centre xyz, t0)        (world, s)
 *   uWaveF[i]   = vec4(gain * impulse / rho xyz, e)
 *   uWaveSpeed  = vec2(alpha, beta)
 *   uWaveTime   = sim time (s)
 *   uWaveCount  = number of active waves
 *   uWaveBound  = vec2(maxDisp, maxInward)
 * Uses the chord distance in world space of the current frame (no
 * per-vertex wave buffers), and no complementary projection.
 * Float32: near the centre (r < 0.25 e) the limit of eq. (10) is used,
 * because the difference in eq. (8a) loses its digits there.
 * Not run in a browser yet (see the work log).
 */
export const SKIN_WAVES_GLSL = /* glsl */ `
uniform vec4 uWaveC[${SKIN_WAVES_GLSL_MAX}];
uniform vec4 uWaveF[${SKIN_WAVES_GLSL_MAX}];
uniform vec2 uWaveSpeed;
uniform float uWaveTime;
uniform int uWaveCount;
uniform vec2 uWaveBound;

float swW(float r, float s, float e) {
  float se2 = s * s + e * e;
  float se = sqrt(se2);
  return (2.0 * s * s + e * e - 3.0 * r * s) / se + r * s * s * s / (se2 * se);
}
float swWdr(float r, float s, float e) {
  float e2 = e * e;
  float s2 = s * s;
  float se2 = s2 + e2;
  float se = sqrt(se2);
  float se3 = se2 * se;
  float se5 = se3 * se2;
  return -3.0 * s / se + s2 * s / se3 + (4.0 * s - 3.0 * r) / se
    - (2.0 * s2 + e2 - 3.0 * r * s) * s / se3 + 3.0 * r * s2 / se3 - 3.0 * r * s2 * s2 / se5;
}
vec2 swAB(float r, float t, float a, float b, float e) {
  if (t <= 0.0) return vec2(0.0);
  if (r < 0.25 * e) {
    float ae = sqrt(a * a * t * t + e * e);
    float be = sqrt(b * b * t * t + e * e);
    float ae7 = ae * ae * ae * ae * ae * ae * ae;
    float be7 = be * be * be * be * be * be * be;
    return vec2(5.0 * t * e * e * e * e / (8.0 * 3.14159265) * (1.0 / ae7 + 2.0 / be7), 0.0);
  }
  float r3 = r * r * r;
  float ka = 1.0 / (16.0 * 3.14159265 * a * r3);
  float kb = 1.0 / (16.0 * 3.14159265 * b * r3);
  float Ua = (swW(r, r + a * t, e) - swW(r, r - a * t, e)) * ka;
  float dUa = (swWdr(r, r + a * t, e) - swWdr(r, r - a * t, e)) * ka - 3.0 * Ua / r;
  float Ub = (swW(r, r + b * t, e) - swW(r, r - b * t, e)) * kb;
  float dUb = (swWdr(r, r + b * t, e) - swWdr(r, r - b * t, e)) * kb - 3.0 * Ub / r;
  return vec2(Ua + 2.0 * Ub + r * dUb, (dUa - dUb) / r);
}
vec3 skinWaveDisplacement(vec3 p, vec3 nrm) {
  vec3 u = vec3(0.0);
  float a = uWaveSpeed.x;
  float b = uWaveSpeed.y;
  for (int i = 0; i < ${SKIN_WAVES_GLSL_MAX}; i++) {
    if (i >= uWaveCount) break;
    float t = uWaveTime - uWaveC[i].w;
    float e = uWaveF[i].w;
    vec3 rv = p - uWaveC[i].xyz;
    float r = length(rv);
    if (t <= 0.0 || r > a * t + 4.0 * e || r < b * t - 4.0 * e) continue;
    vec2 ab = swAB(r, t, a, b, e);
    vec3 f = uWaveF[i].xyz;
    u += ab.x * f + ab.y * dot(rv, f) * rv;
  }
  float m = length(u);
  if (m > 1e-9) {
    float x = clamp(m / uWaveBound.x, 0.0, 9.0);
    float th = (exp(2.0 * x) - 1.0) / (exp(2.0 * x) + 1.0);
    u *= uWaveBound.x * th / m;
  }
  float un = dot(u, nrm);
  if (un < -uWaveBound.y) u += (-uWaveBound.y - un) * nrm;
  return u;
}
`;
