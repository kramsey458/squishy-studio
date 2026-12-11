/**
 * Barycentric surface mode-shape interpolation ("audio-texture", Paper 15:
 * van den Doel, Kry & Pai 2001, FoleyAutomatic, Section 2).
 *
 * Pure, DOM-free, zero-allocation hot path safe for AudioWorkletGlobalScope
 * and Node offline verification.
 *
 * Given a contact point in rest/surface coordinates:
 *   - When surface triangles `surfTris` (3 * nTris, indexed into [0, nSurf - 1])
 *     are available, projects onto the closest triangle via exact Ericson
 *     closest-point-on-triangle and returns `(v0, v1, v2, w0, w1, w2)` with
 *     `w0, w1, w2 >= 0` and `w0 + w1 + w2 = 1`.
 *   - Otherwise falls back to inverse-distance partition-of-unity blending over
 *     the 3 nearest surface vertices so gains still vary continuously across
 *     the surface with zero hard vertex-switch jumps.
 */

function finiteOr(x, fallback) {
  return Number.isFinite(x) ? x : fallback;
}

/**
 * Compute exact barycentric coordinates of the closest point on triangle (A, B, C)
 * to query point P, writing weights into `out[0..2]` and returning squared distance.
 * Standard Voronoi-region decomposition (zero allocations).
 */
export function closestPointOnTriangleBary(
  px, py, pz,
  ax, ay, az,
  bx, by, bz,
  cx, cy, cz,
  outW
) {
  const abx = bx - ax;
  const aby = by - ay;
  const abz = bz - az;
  const acx = cx - ax;
  const acy = cy - ay;
  const acz = cz - az;
  const apx = px - ax;
  const apy = py - ay;
  const apz = pz - az;

  const d1 = abx * apx + aby * apy + abz * apz;
  const d2 = acx * apx + acy * apy + acz * apz;
  if (d1 <= 0.0 && d2 <= 0.0) {
    outW[0] = 1.0;
    outW[1] = 0.0;
    outW[2] = 0.0;
    return apx * apx + apy * apy + apz * apz;
  }

  const bpx = px - bx;
  const bpy = py - by;
  const bpz = pz - bz;
  const d3 = abx * bpx + aby * bpy + abz * bpz;
  const d4 = acx * bpx + acy * bpy + acz * bpz;
  if (d3 >= 0.0 && d4 <= d3) {
    outW[0] = 0.0;
    outW[1] = 1.0;
    outW[2] = 0.0;
    return bpx * bpx + bpy * bpy + bpz * bpz;
  }

  const vc = d1 * d4 - d3 * d2;
  if (vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0) {
    const denom = d1 - d3;
    const v = denom > 1e-12 ? d1 / denom : 0.0;
    const w0 = 1.0 - v;
    outW[0] = w0;
    outW[1] = v;
    outW[2] = 0.0;
    const dx = px - (ax + v * abx);
    const dy = py - (ay + v * aby);
    const dz = pz - (az + v * abz);
    return dx * dx + dy * dy + dz * dz;
  }

  const cpx = px - cx;
  const cpy = py - cy;
  const cpz = pz - cz;
  const d5 = abx * cpx + aby * cpy + abz * cpz;
  const d6 = acx * cpx + acy * cpy + acz * cpz;
  if (d6 >= 0.0 && d5 <= d6) {
    outW[0] = 0.0;
    outW[1] = 0.0;
    outW[2] = 1.0;
    return cpx * cpx + cpy * cpy + cpz * cpz;
  }

  const vb = d5 * d2 - d1 * d6;
  if (vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0) {
    const denom = d2 - d6;
    const w = denom > 1e-12 ? d2 / denom : 0.0;
    outW[0] = 1.0 - w;
    outW[1] = 0.0;
    outW[2] = w;
    const dx = px - (ax + w * acx);
    const dy = py - (ay + w * acy);
    const dz = pz - (az + w * acz);
    return dx * dx + dy * dy + dz * dz;
  }

  const va = d3 * d6 - d5 * d4;
  if (va <= 0.0 && d4 - d3 >= 0.0 && d5 - d6 >= 0.0) {
    const denom = (d4 - d3) + (d5 - d6);
    const w = denom > 1e-12 ? (d4 - d3) / denom : 0.0;
    outW[0] = 0.0;
    outW[1] = 1.0 - w;
    outW[2] = w;
    const qx = bx + w * (cx - bx);
    const qy = by + w * (cy - by);
    const qz = bz + w * (cz - bz);
    const dx = px - qx;
    const dy = py - qy;
    const dz = pz - qz;
    return dx * dx + dy * dy + dz * dz;
  }

  const denom = va + vb + vc;
  const invD = denom > 1e-12 ? 1.0 / denom : 0.0;
  const v = vb * invD;
  const w = vc * invD;
  const u = 1.0 - v - w;
  outW[0] = u;
  outW[1] = v;
  outW[2] = w;
  const qx = ax + v * abx + w * acx;
  const qy = ay + v * aby + w * acy;
  const qz = az + v * abz + w * acz;
  const dx = px - qx;
  const dy = py - qy;
  const dz = pz - qz;
  return dx * dx + dy * dy + dz * dz;
}

/**
 * Pre-indexed surface-triangle lookup helper for fast, zero-allocation
 * barycentric modal gain queries (one triangle search per strike or contact update).
 */
export class ModalGainSampler {
  constructor() {
    this.modes = null;
    /** @type {Uint32Array | null} */
    this.surfTris = null;
    this.nTris = 0;

    // Vertex -> incident triangle CSR adjacency for O(1)-ish search from nearest vertex
    /** @type {Int32Array | null} */
    this._vertTriOff = null;
    /** @type {Int32Array | null} */
    this._vertTriIds = null;

    // Reusable scratch (zero GC in hot path)
    this._tmpW = new Float32Array(3);
    this._bestW = new Float32Array(3);
    this._bestV = new Int32Array(3);
  }

  /**
   * Bind parsed BMOD modal table.
   * @param {any} modes
   */
  setModes(modes) {
    this.modes = modes || null;
    if (this.surfTris && this.modes) {
      this._buildAdjacency();
    }
  }

  /**
   * Supply surface triangles indexed in [0, nSurf - 1] (or volumetric ids
   * automatically remapped via `modes.surfVertIds`).
   * @param {Uint32Array | Int32Array | number[]} tris
   * @param {number} [nTris]
   */
  setSurfaceTriangles(tris, nTris) {
    if (!tris || tris.length < 3) {
      this.surfTris = null;
      this.nTris = 0;
      this._vertTriOff = null;
      this._vertTriIds = null;
      return;
    }
    const count = nTris != null ? (nTris | 0) : Math.floor(tris.length / 3);
    const nSurf = this.modes ? this.modes.nSurf : 0;

    // Detect if indices are already surface-local [0, nSurf-1] or volumetric [0, 3003]
    let maxIdx = 0;
    for (let i = 0; i < count * 3; i++) {
      if (tris[i] > maxIdx) maxIdx = tris[i];
    }

    const out = new Uint32Array(count * 3);
    if (nSurf > 0 && maxIdx >= nSurf && this.modes?.surfVertIds) {
      // Build reverse map volumetric vert id -> surface index
      const volToSurf = new Int32Array(maxIdx + 1).fill(-1);
      const svIds = this.modes.surfVertIds;
      for (let s = 0; s < nSurf; s++) {
        const vid = svIds[s];
        if (vid >= 0 && vid <= maxIdx) volToSurf[vid] = s;
      }
      let validTris = 0;
      for (let t = 0; t < count; t++) {
        const a = volToSurf[tris[t * 3]];
        const b = volToSurf[tris[t * 3 + 1]];
        const c = volToSurf[tris[t * 3 + 2]];
        if (a >= 0 && b >= 0 && c >= 0) {
          out[validTris * 3] = a;
          out[validTris * 3 + 1] = b;
          out[validTris * 3 + 2] = c;
          validTris++;
        }
      }
      this.surfTris = validTris === count ? out : out.subarray(0, validTris * 3);
      this.nTris = validTris;
    } else {
      for (let i = 0; i < count * 3; i++) out[i] = tris[i] >>> 0;
      this.surfTris = out;
      this.nTris = count;
    }

    if (this.modes) {
      this._buildAdjacency();
    }
  }

  _buildAdjacency() {
    if (!this.modes || !this.surfTris || this.nTris === 0) return;
    const nSurf = this.modes.nSurf;
    const tris = this.surfTris;
    const nTris = this.nTris;

    const counts = new Int32Array(nSurf);
    for (let t = 0; t < nTris; t++) {
      const a = tris[t * 3];
      const b = tris[t * 3 + 1];
      const c = tris[t * 3 + 2];
      if (a < nSurf) counts[a]++;
      if (b < nSurf) counts[b]++;
      if (c < nSurf) counts[c]++;
    }
    const off = new Int32Array(nSurf + 1);
    for (let i = 0; i < nSurf; i++) off[i + 1] = off[i] + counts[i];
    const ids = new Int32Array(off[nSurf]);
    const cursor = off.slice();
    for (let t = 0; t < nTris; t++) {
      const a = tris[t * 3];
      const b = tris[t * 3 + 1];
      const c = tris[t * 3 + 2];
      if (a < nSurf) ids[cursor[a]++] = t;
      if (b < nSurf) ids[cursor[b]++] = t;
      if (c < nSurf) ids[cursor[c]++] = t;
    }
    this._vertTriOff = off;
    this._vertTriIds = ids;
  }

  /**
   * Query barycentric interpolation stencil `(v0, v1, v2)` + `(w0, w1, w2)` for 3D point `pos3`.
   * Writes into pre-allocated `outVerts` (Int32Array[3]) and `outWeights` (Float32Array[3])
   * and returns the primary (highest-weight) surface vertex index.
   *
   * @param {number[] | Float32Array | null | undefined} pos3
   * @param {Int32Array} outVerts
   * @param {Float32Array} outWeights
   * @param {boolean} [useBary=true]
   * @returns {number}
   */
  sampleStencil(pos3, outVerts, outWeights, useBary = true) {
    const modes = this.modes;
    if (!modes || modes.nSurf === 0) {
      outVerts[0] = outVerts[1] = outVerts[2] = 0;
      outWeights[0] = 1;
      outWeights[1] = outWeights[2] = 0;
      return -1;
    }

    const sp = modes.surfPos;
    const n = modes.nSurf;
    const px = finiteOr(pos3?.[0], 0);
    const py = finiteOr(pos3?.[1], 0.2);
    const pz = finiteOr(pos3?.[2], 0);

    // Find top-3 nearest surface vertices in one linear scan (1,528 verts -> ~4 us)
    let i0 = 0, i1 = 0, i2 = 0;
    let d0 = Infinity, d1 = Infinity, d2 = Infinity;
    for (let i = 0; i < n; i++) {
      const o = i * 3;
      const dx = sp[o] - px;
      const dy = sp[o + 1] - py;
      const dz = sp[o + 2] - pz;
      const d = dx * dx + dy * dy + dz * dz;
      if (d < d0) {
        d2 = d1; i2 = i1;
        d1 = d0; i1 = i0;
        d0 = d;  i0 = i;
      } else if (d < d1) {
        d2 = d1; i2 = i1;
        d1 = d;  i1 = i;
      } else if (d < d2) {
        d2 = d;  i2 = i;
      }
    }

    if (!useBary) {
      outVerts[0] = i0;
      outVerts[1] = i0;
      outVerts[2] = i0;
      outWeights[0] = 1.0;
      outWeights[1] = 0.0;
      outWeights[2] = 0.0;
      return i0;
    }

    // Exact surface-triangle barycentric projection over triangles incident to top-3 nearest verts
    if (this.surfTris && this._vertTriOff && this._vertTriIds) {
      const tris = this.surfTris;
      const off = this._vertTriOff;
      const ids = this._vertTriIds;
      const tmpW = this._tmpW;

      let bestD2 = Infinity;
      let ba = i0, bb = i0, bc = i0;
      let bw0 = 1.0, bw1 = 0.0, bw2 = 0.0;

      // Check incident triangles of i0, i1, i2 (~18 triangles total, zero alloc)
      const seeds = this._bestV;
      seeds[0] = i0;
      seeds[1] = i1;
      seeds[2] = i2;
      for (let s = 0; s < 3; s++) {
        const sv = seeds[s];
        const start = off[sv];
        const end = off[sv + 1];
        for (let k = start; k < end; k++) {
          const t = ids[k];
          const a = tris[t * 3];
          const b = tris[t * 3 + 1];
          const c = tris[t * 3 + 2];
          const oa = a * 3;
          const ob = b * 3;
          const oc = c * 3;
          const dist2 = closestPointOnTriangleBary(
            px, py, pz,
            sp[oa], sp[oa + 1], sp[oa + 2],
            sp[ob], sp[ob + 1], sp[ob + 2],
            sp[oc], sp[oc + 1], sp[oc + 2],
            tmpW
          );
          if (dist2 < bestD2) {
            bestD2 = dist2;
            ba = a;
            bb = b;
            bc = c;
            bw0 = tmpW[0];
            bw1 = tmpW[1];
            bw2 = tmpW[2];
          }
        }
      }

      if (bestD2 < Infinity) {
        outVerts[0] = ba;
        outVerts[1] = bb;
        outVerts[2] = bc;
        outWeights[0] = bw0;
        outWeights[1] = bw1;
        outWeights[2] = bw2;
        if (bw1 >= bw0 && bw1 >= bw2) return bb;
        if (bw2 >= bw0 && bw2 >= bw1) return bc;
        return ba;
      }
    }

    // Fallback when surfTris not provided: smooth inverse-distance 3-vertex partition of unity
    const eps = 1e-6;
    const inv0 = 1.0 / (d0 + eps);
    const inv1 = 1.0 / (d1 + eps);
    const inv2 = 1.0 / (d2 + eps);
    const invSum = 1.0 / (inv0 + inv1 + inv2);
    outVerts[0] = i0;
    outVerts[1] = i1;
    outVerts[2] = i2;
    outWeights[0] = inv0 * invSum;
    outWeights[1] = inv1 * invSum;
    outWeights[2] = inv2 * invSum;
    return i0;
  }

  /**
   * Project a 3D excitation vector `(vx, vy, vz)` onto the barycentrically
   * interpolated mode shapes `Phi(X, m) = sum_k w_k * Phi[v_k, m]` for all
   * `nModes` modes, writing raw projections into `outProj[0..nModes-1]`.
   * Zero heap allocations.
   *
   * @param {Int32Array} verts3
   * @param {Float32Array} weights3
   * @param {number} vx
   * @param {number} vy
   * @param {number} vz
   * @param {Float32Array} outProj
   * @param {number} nModes
   */
  projectModeShapes(verts3, weights3, vx, vy, vz, outProj, nModes) {
    const modes = this.modes;
    if (!modes) return;
    const phiI8 = modes.phiI8;
    const modeScale = modes.modeScale;
    const stride = modes.nModes * 3;
    const base0 = verts3[0] * stride;
    const base1 = verts3[1] * stride;
    const base2 = verts3[2] * stride;
    const w0 = weights3[0];
    const w1 = weights3[1];
    const w2 = weights3[2];
    const inv127 = 1.0 / 127.0;

    for (let m = 0; m < nModes; m++) {
      const m3 = m * 3;
      const o0 = base0 + m3;
      const o1 = base1 + m3;
      const o2 = base2 + m3;
      const px = w0 * phiI8[o0] + w1 * phiI8[o1] + w2 * phiI8[o2];
      const py = w0 * phiI8[o0 + 1] + w1 * phiI8[o1 + 1] + w2 * phiI8[o2 + 1];
      const pz = w0 * phiI8[o0 + 2] + w1 * phiI8[o1 + 2] + w2 * phiI8[o2 + 2];
      outProj[m] = (px * vx + py * vy + pz * vz) * (modeScale[m] * inv127);
    }
  }
}
