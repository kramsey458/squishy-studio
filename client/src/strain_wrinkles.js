/**
 * Collision-Safe Principal-Strain Micro-Wrinkles, Double-Angle Smoothing &
 * Maxwell Photoelastic Retardation Math (C10 + C21).
 *
 * Pure zero-DOM ES module operating directly on protocol v1 surface arrays
 * (`TOPOLOGY.tri`, `TOPOLOGY.rest_pos`, `TOPOLOGY.weld`, `SNAPSHOT.pos`,
 * `VERTEX_ATTR.frost`).
 *
 * Safety & visual invariants:
 * - Zero matrix inversions per frame (closed-form 2D Cauchy-Green eigen-decomp)
 * - Flip-free double-angle smoothing (A_t * cos(2*theta), A_t * sin(2*theta))
 *   across weld groups so wrinkle orientation never flips across triangle seams
 * - Strictly non-positive inward relief depth (delta_n <= 0 everywhere) so
 *   surface detail never protrudes past the simulated physics hull
 * - Zero per-frame heap allocations inside `update()`
 */

export const WRINKLE_COMPRESS_THRESHOLD = 0.92;
export const MAX_INWARD_RELIEF_M = 0.0028; // 2.8 mm max inward shading relief
export const STRESS_OPTIC_C = 2.869e-5; // Calibrated on boop.npz (Appendix C.2)
export const HERO_WAVELENGTHS_M = Object.freeze([650e-9, 532e-9, 460e-9]);

function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

/**
 * Evaluate Maxwell 3-wavelength hero photoelastic RGB interference color and
 * fringe order for deviatoric stretch `devStrain = lam1 - lam2` and optical
 * thickness `thicknessM` (metres).
 *
 * @param {number} devStrain >= 0
 * @param {number} thicknessM Optical thickness d in metres (clamped [0.005, 0.25])
 * @param {number} [principalAngle=0] Principal compression angle in radians
 * @param {number} [fwidthPhi=0] Optional screen-space retardation gradient for anti-aliasing
 */
export function evaluatePhotoelasticRGB(devStrain, thicknessM, principalAngle = 0, fwidthPhi = 0) {
  const ds = Math.max(0, Number.isFinite(devStrain) ? devStrain : 0);
  const d = clamp(Number.isFinite(thicknessM) ? thicknessM : 0.08, 0.005, 0.25);
  const aa = Math.exp(-0.35 * fwidthPhi * fwidthPhi);
  const isoclinic = 1.0 - 0.35 * Math.pow(Math.cos(2.0 * principalAngle), 2);
  const rgb = [0, 0, 0];
  for (let c = 0; c < 3; c++) {
    const phi = (2.0 * Math.PI * STRESS_OPTIC_C * ds * d) / HERO_WAVELENGTHS_M[c];
    const iso = 0.5 * (1.0 - Math.cos(phi) * aa);
    rgb[c] = clamp(iso * isoclinic, 0, 1);
  }
  const greenFringeOrder = (STRESS_OPTIC_C * ds * d) / HERO_WAVELENGTHS_M[1];
  return { rgb, greenFringeOrder, isoclinic };
}

/**
 * Per-frame zero-allocation Cauchy-Green 2D surface principal-strain &
 * collision-safe wrinkle field evaluator.
 */
export class PrincipalStrainField {
  /**
   * @param {number} maxVerts
   * @param {number} maxTris
   */
  constructor(maxVerts = 20000, maxTris = 40000) {
    this.maxVerts = maxVerts;
    this.maxTris = maxTris;
    this.nVerts = 0;
    this.nTris = 0;

    // Precomputed rest-pose per-triangle inverse 2D tangent coordinates
    this.triA = new Uint32Array(maxTris);
    this.triB = new Uint32Array(maxTris);
    this.triC = new Uint32Array(maxTris);
    this.triActive = new Uint8Array(maxTris);
    this.invX1 = new Float32Array(maxTris);
    this.x2 = new Float32Array(maxTris);
    this.invY2 = new Float32Array(maxTris);
    this.restArea = new Float32Array(maxTris);

    // Per-vertex weld representative
    this.weld = new Uint32Array(maxVerts);

    // Per-vertex accumulation & output buffers (packed Float32Array(nVerts * 4) ready for WebGL2)
    // Layout per vertex: [lam1, lam2, cos2Theta, sin2Theta]
    this.vertexStrain = new Float32Array(maxVerts * 4);
    // Layout per vertex: [inwardReliefM (<= 0), wrinkleAmp (0..1), goosebumpAmp (0..1), devStrain (>= 0)]
    this.vertexWrinkle = new Float32Array(maxVerts * 4);

    // Scratch accumulators
    this._accWeight = new Float32Array(maxVerts);
    this._accLam1 = new Float32Array(maxVerts);
    this._accLam2 = new Float32Array(maxVerts);
    this._accCos2 = new Float32Array(maxVerts);
    this._accSin2 = new Float32Array(maxVerts);

    // Per-frame summary statistics
    this.stats = {
      activeTris: 0,
      wrinkleTris: 0,
      wrinkleCoverage: 0,
      maxLam1: 1.0,
      minLam2: 1.0,
      maxDevStrain: 0.0,
      maxOutwardRelief: 0.0, // must always be <= 0
    };
  }

  /**
   * Rebuild rest-pose tangent frames once on `topoDirty`.
   *
   * @param {{
   *   tri: Uint32Array | Int32Array,
   *   restPos: Float32Array,
   *   weld?: Uint32Array | null,
   *   triMaterial?: Uint8Array | null,
   *   nVerts: number,
   *   nTris: number,
   * }} topo
   */
  buildFromTopology(topo) {
    const nVerts = Math.min(this.maxVerts, topo.nVerts | 0);
    const nTris = Math.min(this.maxTris, topo.nTris | 0);
    this.nVerts = nVerts;
    this.nTris = nTris;

    if (topo.weld) {
      for (let v = 0; v < nVerts; v++) {
        const w = topo.weld[v];
        this.weld[v] = w < nVerts ? w : v;
      }
    } else {
      for (let v = 0; v < nVerts; v++) this.weld[v] = v;
    }

    const tri = topo.tri;
    const rp = topo.restPos;
    const mat = topo.triMaterial || null;

    let activeCount = 0;
    for (let t = 0; t < nTris; t++) {
      if (mat && mat[t] === 2) {
        this.triActive[t] = 0;
        continue;
      }
      const a = tri[t * 3];
      const b = tri[t * 3 + 1];
      const c = tri[t * 3 + 2];
      if (a >= nVerts || b >= nVerts || c >= nVerts || a === b || b === c || a === c) {
        this.triActive[t] = 0;
        continue;
      }

      const oa = a * 3;
      const ob = b * 3;
      const oc = c * 3;
      const e1x = rp[ob] - rp[oa];
      const e1y = rp[ob + 1] - rp[oa + 1];
      const e1z = rp[ob + 2] - rp[oa + 2];
      const e2x = rp[oc] - rp[oa];
      const e2y = rp[oc + 1] - rp[oa + 1];
      const e2z = rp[oc + 2] - rp[oa + 2];

      const x1 = Math.hypot(e1x, e1y, e1z);
      if (x1 < 1e-8) {
        this.triActive[t] = 0;
        continue;
      }
      const invX1 = 1.0 / x1;
      const u1x = e1x * invX1;
      const u1y = e1y * invX1;
      const u1z = e1z * invX1;

      const x2 = e2x * u1x + e2y * u1y + e2z * u1z;
      const px = e2x - x2 * u1x;
      const py = e2y - x2 * u1y;
      const pz = e2z - x2 * u1z;
      const y2 = Math.hypot(px, py, pz);
      if (y2 < 1e-8) {
        this.triActive[t] = 0;
        continue;
      }

      this.triA[t] = a;
      this.triB[t] = b;
      this.triC[t] = c;
      this.invX1[t] = invX1;
      this.x2[t] = x2;
      this.invY2[t] = 1.0 / y2;
      this.restArea[t] = 0.5 * x1 * y2;
      this.triActive[t] = 1;
      activeCount++;
    }
    this.stats.activeTris = activeCount;
    return activeCount;
  }

  /**
   * Evaluate exact 2D Cauchy-Green principal stretches, double-angle smoothed
   * wrinkle directions, and collision-safe inward-only relief depth (<= 0).
   * Strictly zero heap allocations.
   *
   * @param {Float32Array} pos Current world vertex positions (3 * nVerts)
   * @param {Uint8Array | null} [vattr=null] Optional VERTEX_ATTR (4 * nVerts: frost, soften, glue, damage)
   * @param {number} [flinchLevel=0] Optional goosebump boost from flinch/anticipation [0..1]
   */
  update(pos, vattr = null, flinchLevel = 0) {
    const nVerts = this.nVerts;
    const nTris = this.nTris;
    const accW = this._accWeight;
    const accL1 = this._accLam1;
    const accL2 = this._accLam2;
    const accC2 = this._accCos2;
    const accS2 = this._accSin2;

    accW.fill(0, 0, nVerts);
    accL1.fill(0, 0, nVerts);
    accL2.fill(0, 0, nVerts);
    accC2.fill(0, 0, nVerts);
    accS2.fill(0, 0, nVerts);

    const triA = this.triA;
    const triB = this.triB;
    const triC = this.triC;
    const triActive = this.triActive;
    const invX1Arr = this.invX1;
    const x2Arr = this.x2;
    const invY2Arr = this.invY2;
    const restAreaArr = this.restArea;
    const weld = this.weld;

    let activeTris = 0;
    let wrinkleTris = 0;
    let maxLam1 = 1.0;
    let minLam2 = 1.0;
    let maxDev = 0.0;

    for (let t = 0; t < nTris; t++) {
      if (triActive[t] === 0) continue;
      activeTris++;

      const a = triA[t];
      const b = triB[t];
      const c = triC[t];
      const oa = a * 3;
      const ob = b * 3;
      const oc = c * 3;

      const invX1 = invX1Arr[t];
      const x2 = x2Arr[t];
      const invY2 = invY2Arr[t];

      // Columns f1, f2 of the 3x2 surface deformation gradient F
      const d1x = pos[ob] - pos[oa];
      const d1y = pos[ob + 1] - pos[oa + 1];
      const d1z = pos[ob + 2] - pos[oa + 2];
      const f1x = d1x * invX1;
      const f1y = d1y * invX1;
      const f1z = d1z * invX1;

      const d2x = pos[oc] - pos[oa];
      const d2y = pos[oc + 1] - pos[oa + 1];
      const d2z = pos[oc + 2] - pos[oa + 2];
      const f2x = (d2x - x2 * f1x) * invY2;
      const f2y = (d2y - x2 * f1y) * invY2;
      const f2z = (d2z - x2 * f1z) * invY2;

      // Right Cauchy-Green 2x2 symmetric tensor C = F^T F
      const c11 = f1x * f1x + f1y * f1y + f1z * f1z;
      const c22 = f2x * f2x + f2y * f2y + f2z * f2z;
      const c12 = f1x * f2x + f1y * f2y + f1z * f2z;

      const halfTrace = 0.5 * (c11 + c22);
      const halfDiff = 0.5 * (c11 - c22);
      const disc = Math.sqrt(halfDiff * halfDiff + c12 * c12);

      const lam1 = Math.sqrt(Math.max(1e-12, halfTrace + disc));
      const lam2 = Math.sqrt(Math.max(1e-12, halfTrace - disc));
      const dev = lam1 - lam2;

      if (lam1 > maxLam1) maxLam1 = lam1;
      if (lam2 < minLam2) minLam2 = lam2;
      if (dev > maxDev) maxDev = dev;
      if (lam2 < WRINKLE_COMPRESS_THRESHOLD) wrinkleTris++;

      // Flip-free double-angle of principal compression axis (theta_min = theta_max + pi/2):
      // cos(2*theta_min) = -cos(2*theta_max) = -halfDiff / disc
      // sin(2*theta_min) = -sin(2*theta_max) = -c12 / disc
      let cos2 = 0;
      let sin2 = 0;
      if (disc > 1e-8) {
        const invDisc = 1.0 / disc;
        cos2 = -halfDiff * invDisc;
        sin2 = -c12 * invDisc;
      }

      const w = restAreaArr[t];
      const wa = weld[a];
      const wb = weld[b];
      const wc = weld[c];

      accW[wa] += w;
      accL1[wa] += w * lam1;
      accL2[wa] += w * lam2;
      accC2[wa] += w * cos2;
      accS2[wa] += w * sin2;

      accW[wb] += w;
      accL1[wb] += w * lam1;
      accL2[wb] += w * lam2;
      accC2[wb] += w * cos2;
      accS2[wb] += w * sin2;

      accW[wc] += w;
      accL1[wc] += w * lam1;
      accL2[wc] += w * lam2;
      accC2[wc] += w * cos2;
      accS2[wc] += w * sin2;
    }

    // Finalize per-vertex strain & collision-safe inward-only relief (delta_n <= 0!)
    const vStrain = this.vertexStrain;
    const vWrinkle = this.vertexWrinkle;
    const flinch = clamp(Number.isFinite(flinchLevel) ? flinchLevel : 0, 0, 1);
    let maxOutward = -Infinity;

    for (let v = 0; v < nVerts; v++) {
      const rep = weld[v];
      const wSum = accW[rep];
      let l1 = 1.0;
      let l2 = 1.0;
      let c2 = 1.0;
      let s2 = 0.0;
      if (wSum > 1e-12) {
        const invW = 1.0 / wSum;
        l1 = accL1[rep] * invW;
        l2 = accL2[rep] * invW;
        c2 = accC2[rep] * invW;
        s2 = accS2[rep] * invW;
        const mag = Math.hypot(c2, s2);
        if (mag > 1e-6) {
          c2 /= mag;
          s2 /= mag;
        }
      }

      const dev = Math.max(0, l1 - l2);
      const comp = clamp((WRINKLE_COMPRESS_THRESHOLD - l2) / 0.38, 0, 1);
      // Smoothstep buckle amplitude
      const wrinkleAmp = comp * comp * (3.0 - 2.0 * comp);
      const frost = vattr ? vattr[v * 4] / 255.0 : 0.0;
      const goosebumpAmp = clamp(Math.max(frost * 0.85, flinch * 0.75), 0, 1);

      // Strictly inward-only relief depth (<= 0.0 always -> zero hull penetration!)
      const inwardReliefM = -MAX_INWARD_RELIEF_M * clamp(wrinkleAmp + 0.25 * goosebumpAmp, 0, 1);
      if (inwardReliefM > maxOutward) maxOutward = inwardReliefM;

      const o = v * 4;
      vStrain[o] = l1;
      vStrain[o + 1] = l2;
      vStrain[o + 2] = c2;
      vStrain[o + 3] = s2;

      vWrinkle[o] = inwardReliefM;
      vWrinkle[o + 1] = wrinkleAmp;
      vWrinkle[o + 2] = goosebumpAmp;
      vWrinkle[o + 3] = dev;
    }

    this.stats.activeTris = activeTris;
    this.stats.wrinkleTris = wrinkleTris;
    this.stats.wrinkleCoverage = activeTris > 0 ? wrinkleTris / activeTris : 0;
    this.stats.maxLam1 = maxLam1;
    this.stats.minLam2 = minLam2;
    this.stats.maxDevStrain = maxDev;
    this.stats.maxOutwardRelief = nVerts > 0 ? maxOutward : 0;
    return this.stats;
  }
}
