/**
 * Allocation-free client-side smooth normal and weld-group computation (§1.4, §2.2).
 *
 * - Vertices sharing the same weld representative (`weld[weld[i]] == weld[i]`)
 *   receive their averaged position and summed smooth normal.
 * - Triangles with tri_material === 2 (hidden) are skipped and add nothing.
 * - Normals are accumulated separately for material 0 (skin) and material 1
 *   (interior) so the rim between skin and torn interior stays crisp.
 */

export class SurfaceBuffers {
  /**
   * Pre-allocate working buffers once to HELLO.limits.
   * @param {number} maxVerts
   * @param {number} maxTris
   */
  constructor(maxVerts, maxTris) {
    this.maxVerts = maxVerts;
    this.maxTris = maxTris;

    this.weldedPos = new Float32Array(maxVerts * 3);
    this.weldCount = new Uint16Array(maxVerts);

    this.skinNormals = new Float32Array(maxVerts * 3);
    this.interiorNormals = new Float32Array(maxVerts * 3);

    this.skinIndices = new Uint32Array(maxTris * 3);
    this.interiorIndices = new Uint32Array(maxTris * 3);

    this.skinIndexCount = 0;
    this.interiorIndexCount = 0;

    // Bitmask per vertex: bit 0 = used by skin tri, bit 1 = used by interior tri.
    // Vertices with (flags === 3) sit on the sharp tear rim between skin and interior.
    this.vertMatMask = new Uint8Array(maxVerts);
    this.weldedVAttr = new Float32Array(maxVerts * 4);

    // Pre-allocated surface strain & wobble buffers (2 floats/vert: [signedStrain, wobbleEnergy])
    // Computed honestly from simulated triangle area vs rest area — zero vertex displacement.
    this.restSkinTriArea2 = new Float32Array(maxTris);
    this.hasRestAreas = false;
    this.vertStrain = new Float32Array(maxVerts * 2);
    this._prevStrain = new Float32Array(maxVerts);
    this._strainWeight = new Float32Array(maxVerts);

    // Pre-allocated per-body bounding stats (up to 4 bodies)
    this.bodyBounds = [];
    for (let i = 0; i < 4; i++) {
      this.bodyBounds.push({
        count: 0,
        minX: 0,
        maxX: 0,
        minY: 0,
        maxY: 0,
        minZ: 0,
        maxZ: 0,
        comX: 0,
        comY: 0,
        comZ: 0,
        radiusXZ: 0.14,
      });
    }
  }

  /**
   * Rebuild material index buffers when TOPOLOGY or TOPO_DIFF changes.
   * Also updates vertMatMask to mark sharp skin/interior rim vertices and
   * caches rest skin triangle areas for zero-cost strain shading.
   * @param {Uint32Array} tri
   * @param {Uint8Array} triMaterial
   * @param {number} nTris
   * @param {number} [nVerts]
   * @param {Float32Array | null} [restPos]
   */
  rebuildIndices(tri, triMaterial, nTris, nVerts = this.maxVerts, restPos = null) {
    const skinIdx = this.skinIndices;
    const intIdx = this.interiorIndices;
    const matMask = this.vertMatMask;
    const clearN = Math.min(nVerts, this.maxVerts);
    matMask.fill(0, 0, clearN);

    let si = 0;
    let ii = 0;
    for (let t = 0; t < nTris; t++) {
      const mat = triMaterial[t];
      if (mat === 2) continue;
      const base = t * 3;
      const a = tri[base];
      const b = tri[base + 1];
      const c = tri[base + 2];
      if (mat === 1) {
        intIdx[ii++] = a;
        intIdx[ii++] = b;
        intIdx[ii++] = c;
        if (a < this.maxVerts) matMask[a] |= 2;
        if (b < this.maxVerts) matMask[b] |= 2;
        if (c < this.maxVerts) matMask[c] |= 2;
      } else {
        skinIdx[si++] = a;
        skinIdx[si++] = b;
        skinIdx[si++] = c;
        if (a < this.maxVerts) matMask[a] |= 1;
        if (b < this.maxVerts) matMask[b] |= 1;
        if (c < this.maxVerts) matMask[c] |= 1;
      }
    }
    this.skinIndexCount = si;
    this.interiorIndexCount = ii;

    if (restPos) {
      this.computeRestSkinAreas(restPos);
    } else {
      this.hasRestAreas = false;
    }
  }

  /**
   * Precompute 2 * rest area for every skin triangle from rest_pos (once per topology).
   * @param {Float32Array} restPos
   */
  computeRestSkinAreas(restPos) {
    const idx = this.skinIndices;
    const count = this.skinIndexCount;
    const out = this.restSkinTriArea2;
    let t = 0;
    for (let k = 0; k < count; k += 3, t++) {
      const ao = idx[k] * 3;
      const bo = idx[k + 1] * 3;
      const co = idx[k + 2] * 3;
      const abx = restPos[bo] - restPos[ao];
      const aby = restPos[bo + 1] - restPos[ao + 1];
      const abz = restPos[bo + 2] - restPos[ao + 2];
      const acx = restPos[co] - restPos[ao];
      const acy = restPos[co + 1] - restPos[ao + 1];
      const acz = restPos[co + 2] - restPos[ao + 2];
      const nx = aby * acz - abz * acy;
      const ny = abz * acx - abx * acz;
      const nz = abx * acy - aby * acx;
      out[t] = Math.max(1e-9, Math.hypot(nx, ny, nz));
    }
    this.hasRestAreas = true;
    this._prevStrain.fill(0);
    this.vertStrain.fill(0);
  }

  /**
   * Average normalized VERTEX_ATTR channels (frost, soften, glue, damage in [0, 1])
   * across each weld group so intact seams show zero attribute discontinuity.
   * @param {Uint8Array} vattr
   * @param {Uint32Array} weld
   * @param {number} nVerts
   */
  updateWeldedVertexAttrs(vattr, weld, nVerts) {
    const out = this.weldedVAttr;
    const wc = this.weldCount;
    const inv255 = 1.0 / 255.0;

    for (let i = 0; i < nVerts; i++) {
      wc[i] = 0;
      const o = i * 4;
      out[o] = 0;
      out[o + 1] = 0;
      out[o + 2] = 0;
      out[o + 3] = 0;
    }
    for (let i = 0; i < nVerts; i++) {
      const r = weld[i] < nVerts ? weld[i] : i;
      const ro = r * 4;
      const io = i * 4;
      out[ro] += vattr[io] * inv255;
      out[ro + 1] += vattr[io + 1] * inv255;
      out[ro + 2] += vattr[io + 2] * inv255;
      out[ro + 3] += vattr[io + 3] * inv255;
      wc[r]++;
    }
    for (let i = 0; i < nVerts; i++) {
      const c = wc[i];
      if (c > 1) {
        const inv = 1.0 / c;
        const o = i * 4;
        out[o] *= inv;
        out[o + 1] *= inv;
        out[o + 2] *= inv;
        out[o + 3] *= inv;
      }
    }
    for (let i = 0; i < nVerts; i++) {
      const r = weld[i] < nVerts ? weld[i] : i;
      if (r !== i) {
        const ro = r * 4;
        const io = i * 4;
        out[io] = out[ro];
        out[io + 1] = out[ro + 1];
        out[io + 2] = out[ro + 2];
        out[io + 3] = out[ro + 3];
      }
    }
  }

  /**
   * Compute welded positions, per-material smooth normals, and honest per-vertex
   * surface area strain + wobble rate in place (zero allocations).
   * @param {Float32Array} srcPos
   * @param {Uint32Array} weld
   * @param {number} nVerts
   * @param {number} [dtSec=0.01667]
   * @param {boolean} [discontinuity=false]
   */
  updatePositionsAndNormals(srcPos, weld, nVerts, dtSec = 1 / 60, discontinuity = false) {
    const wp = this.weldedPos;
    const wc = this.weldCount;

    // 1. Average positions across each weld group.
    for (let i = 0; i < nVerts; i++) {
      wc[i] = 0;
      const o = i * 3;
      wp[o] = 0;
      wp[o + 1] = 0;
      wp[o + 2] = 0;
    }
    for (let i = 0; i < nVerts; i++) {
      const r = weld[i] < nVerts ? weld[i] : i;
      const ro = r * 3;
      const io = i * 3;
      wp[ro] += srcPos[io];
      wp[ro + 1] += srcPos[io + 1];
      wp[ro + 2] += srcPos[io + 2];
      wc[r]++;
    }
    for (let i = 0; i < nVerts; i++) {
      const c = wc[i];
      if (c > 1) {
        const inv = 1.0 / c;
        const o = i * 3;
        wp[o] *= inv;
        wp[o + 1] *= inv;
        wp[o + 2] *= inv;
      }
    }
    for (let i = 0; i < nVerts; i++) {
      const r = weld[i] < nVerts ? weld[i] : i;
      if (r !== i) {
        const ro = r * 3;
        const io = i * 3;
        wp[io] = wp[ro];
        wp[io + 1] = wp[ro + 1];
        wp[io + 2] = wp[ro + 2];
      }
    }

    // 2. Accumulate area-weighted face normals (and honest skin area strain) onto weld reps.
    accumulateMaterialNormals(
      wp,
      weld,
      this.skinIndices,
      this.skinIndexCount,
      this.skinNormals,
      nVerts,
      this.hasRestAreas ? this.restSkinTriArea2 : null,
      this.vertStrain,
      this._prevStrain,
      this._strainWeight,
      dtSec,
      discontinuity
    );
    if (this.interiorIndexCount > 0) {
      accumulateMaterialNormals(
        wp,
        weld,
        this.interiorIndices,
        this.interiorIndexCount,
        this.interiorNormals,
        nVerts,
        null,
        null,
        null,
        null,
        dtSec,
        discontinuity
      );
    }
  }

  /**
   * Compute per-body bounding box, COM, and XZ footprint radius in one allocation-free scan
   * over active (non-parked) welded positions.
   * @param {Uint8Array} bodyArr
   * @param {Uint16Array} pieceArr
   * @param {number} nVerts
   */
  computeBodyBounds(bodyArr, pieceArr, nVerts) {
    const bounds = this.bodyBounds;
    for (let b = 0; b < bounds.length; b++) {
      const bb = bounds[b];
      bb.count = 0;
      bb.minX = Infinity;
      bb.maxX = -Infinity;
      bb.minY = Infinity;
      bb.maxY = -Infinity;
      bb.minZ = Infinity;
      bb.maxZ = -Infinity;
      bb.comX = 0;
      bb.comY = 0;
      bb.comZ = 0;
      bb.radiusXZ = 0.14;
    }
    const wp = this.weldedPos;
    for (let i = 0; i < nVerts; i++) {
      if (pieceArr[i] === 0xffff) continue;
      const bid = bodyArr[i];
      if (bid >= bounds.length) continue;
      const bb = bounds[bid];
      const o = i * 3;
      const x = wp[o];
      const y = wp[o + 1];
      const z = wp[o + 2];
      if (x < bb.minX) bb.minX = x;
      if (x > bb.maxX) bb.maxX = x;
      if (y < bb.minY) bb.minY = y;
      if (y > bb.maxY) bb.maxY = y;
      if (z < bb.minZ) bb.minZ = z;
      if (z > bb.maxZ) bb.maxZ = z;
      bb.comX += x;
      bb.comY += y;
      bb.comZ += z;
      bb.count++;
    }
    for (let b = 0; b < bounds.length; b++) {
      const bb = bounds[b];
      if (bb.count > 0) {
        const inv = 1.0 / bb.count;
        bb.comX *= inv;
        bb.comY *= inv;
        bb.comZ *= inv;
        const rx = 0.5 * (bb.maxX - bb.minX);
        const rz = 0.5 * (bb.maxZ - bb.minZ);
        bb.radiusXZ = Math.max(0.06, 0.5 * (rx + rz));
      }
    }
    return bounds;
  }
}

/**
 * @param {Float32Array} pos
 * @param {Uint32Array} weld
 * @param {Uint32Array} indices
 * @param {number} indexCount
 * @param {Float32Array} outNorm
 * @param {number} nVerts
 * @param {Float32Array | null} [restArea2]
 * @param {Float32Array | null} [outStrain]
 * @param {Float32Array | null} [prevStrain]
 * @param {Float32Array | null} [strainWeight]
 * @param {number} [dtSec]
 * @param {boolean} [discontinuity]
 */
function accumulateMaterialNormals(
  pos,
  weld,
  indices,
  indexCount,
  outNorm,
  nVerts,
  restArea2 = null,
  outStrain = null,
  prevStrain = null,
  strainWeight = null,
  dtSec = 1 / 60,
  discontinuity = false
) {
  outNorm.fill(0, 0, nVerts * 3);
  const doStrain = Boolean(restArea2 && outStrain && prevStrain && strainWeight);
  if (doStrain) {
    strainWeight.fill(0, 0, nVerts);
    for (let i = 0; i < nVerts; i++) {
      outStrain[i * 2] = 0;
    }
  }

  let triIdx = 0;
  for (let k = 0; k < indexCount; k += 3, triIdx++) {
    const a = indices[k];
    const b = indices[k + 1];
    const c = indices[k + 2];
    const ao = a * 3;
    const bo = b * 3;
    const co = c * 3;

    const abx = pos[bo] - pos[ao];
    const aby = pos[bo + 1] - pos[ao + 1];
    const abz = pos[bo + 2] - pos[ao + 2];

    const acx = pos[co] - pos[ao];
    const acy = pos[co + 1] - pos[ao + 1];
    const acz = pos[co + 2] - pos[ao + 2];

    const nx = aby * acz - abz * acy;
    const ny = abz * acx - abx * acz;
    const nz = abx * acy - aby * acx;

    const ria = weld[a] < nVerts ? weld[a] : a;
    const rib = weld[b] < nVerts ? weld[b] : b;
    const ric = weld[c] < nVerts ? weld[c] : c;

    const ra = ria * 3;
    const rb = rib * 3;
    const rc = ric * 3;

    outNorm[ra] += nx;
    outNorm[ra + 1] += ny;
    outNorm[ra + 2] += nz;

    outNorm[rb] += nx;
    outNorm[rb + 1] += ny;
    outNorm[rb + 2] += nz;

    outNorm[rc] += nx;
    outNorm[rc + 1] += ny;
    outNorm[rc + 2] += nz;

    if (doStrain) {
      const restA2 = restArea2[triIdx];
      if (restA2 > 1e-9) {
        const curA2 = Math.hypot(nx, ny, nz);
        const ratio = curA2 / restA2;
        // Signed log area strain: negative = compressed/squashed, positive = stretched
        let s = ratio > 0.25 ? Math.log(ratio) : -1.386;
        if (s < -1.0) s = -1.0;
        else if (s > 1.0) s = 1.0;
        const w = restA2;
        outStrain[ria * 2] += s * w;
        strainWeight[ria] += w;
        outStrain[rib * 2] += s * w;
        strainWeight[rib] += w;
        outStrain[ric * 2] += s * w;
        strainWeight[ric] += w;
      }
    }
  }

  const safeDt = Math.max(0.004, Math.min(0.05, dtSec || 1 / 60));
  const wobbleDecay = Math.exp(-safeDt / 0.14);

  // Normalize weld representatives and scatter to welded members.
  for (let i = 0; i < nVerts; i++) {
    if (weld[i] !== i) continue;
    const o = i * 3;
    const nx = outNorm[o];
    const ny = outNorm[o + 1];
    const nz = outNorm[o + 2];
    const len = Math.hypot(nx, ny, nz);
    if (len > 1e-12) {
      const inv = 1.0 / len;
      outNorm[o] = nx * inv;
      outNorm[o + 1] = ny * inv;
      outNorm[o + 2] = nz * inv;
    } else {
      outNorm[o] = 0;
      outNorm[o + 1] = 1;
      outNorm[o + 2] = 0;
    }

    if (doStrain) {
      const w = strainWeight[i];
      const s = w > 1e-10 ? outStrain[i * 2] / w : 0;
      outStrain[i * 2] = s;
      if (discontinuity) {
        outStrain[i * 2 + 1] = 0;
      } else {
        const rate = Math.abs(s - prevStrain[i]) / safeDt;
        const instantWobble = Math.min(1.0, rate * 0.22);
        outStrain[i * 2 + 1] = Math.max(outStrain[i * 2 + 1] * wobbleDecay, instantWobble);
      }
      prevStrain[i] = s;
    }
  }
  for (let i = 0; i < nVerts; i++) {
    const r = weld[i] < nVerts ? weld[i] : i;
    if (r !== i) {
      const ro = r * 3;
      const io = i * 3;
      outNorm[io] = outNorm[ro];
      outNorm[io + 1] = outNorm[ro + 1];
      outNorm[io + 2] = outNorm[ro + 2];
      if (doStrain) {
        outStrain[i * 2] = outStrain[r * 2];
        outStrain[i * 2 + 1] = outStrain[r * 2 + 1];
      }
    }
  }
}

/**
 * Determine whether all surface vertices of a given body's part (e.g. "head")
 * are parked (piece === 0xFFFF). Returns false if the part has at least one
 * active (non-parked) vertex or if no vertices belong to that part.
 *
 * @param {Uint8Array} bodyArr
 * @param {Uint8Array} partArr
 * @param {Uint16Array} pieceArr
 * @param {number} nVerts
 * @param {number} bodyId
 * @param {number} partId
 * @returns {boolean}
 */
export function isBodyPartAllParked(bodyArr, partArr, pieceArr, nVerts, bodyId, partId) {
  let found = 0;
  for (let i = 0; i < nVerts; i++) {
    if (bodyArr[i] === bodyId && partArr[i] === partId) {
      found++;
      if (pieceArr[i] !== 0xffff) {
        return false;
      }
    }
  }
  return found > 0;
}
