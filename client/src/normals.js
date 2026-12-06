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
  }

  /**
   * Rebuild material index buffers when TOPOLOGY or TOPO_DIFF changes.
   * Also updates vertMatMask to mark sharp skin/interior rim vertices.
   * @param {Uint32Array} tri
   * @param {Uint8Array} triMaterial
   * @param {number} nTris
   * @param {number} [nVerts]
   */
  rebuildIndices(tri, triMaterial, nTris, nVerts = this.maxVerts) {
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
   * Compute welded positions and per-material smooth normals in place.
   * @param {Float32Array} srcPos
   * @param {Uint32Array} weld
   * @param {number} nVerts
   */
  updatePositionsAndNormals(srcPos, weld, nVerts) {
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

    // 2. Accumulate area-weighted face normals per material onto weld reps.
    accumulateMaterialNormals(
      wp,
      weld,
      this.skinIndices,
      this.skinIndexCount,
      this.skinNormals,
      nVerts
    );
    if (this.interiorIndexCount > 0) {
      accumulateMaterialNormals(
        wp,
        weld,
        this.interiorIndices,
        this.interiorIndexCount,
        this.interiorNormals,
        nVerts
      );
    }
  }
}

/**
 * @param {Float32Array} pos
 * @param {Uint32Array} weld
 * @param {Uint32Array} indices
 * @param {number} indexCount
 * @param {Float32Array} outNorm
 * @param {number} nVerts
 */
function accumulateMaterialNormals(pos, weld, indices, indexCount, outNorm, nVerts) {
  outNorm.fill(0, 0, nVerts * 3);
  for (let k = 0; k < indexCount; k += 3) {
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

    const ra = (weld[a] < nVerts ? weld[a] : a) * 3;
    const rb = (weld[b] < nVerts ? weld[b] : b) * 3;
    const rc = (weld[c] < nVerts ? weld[c] : c) * 3;

    outNorm[ra] += nx;
    outNorm[ra + 1] += ny;
    outNorm[ra + 2] += nz;

    outNorm[rb] += nx;
    outNorm[rb + 1] += ny;
    outNorm[rb + 2] += nz;

    outNorm[rc] += nx;
    outNorm[rc + 1] += ny;
    outNorm[rc + 2] += nz;
  }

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
  }
  for (let i = 0; i < nVerts; i++) {
    const r = weld[i] < nVerts ? weld[i] : i;
    if (r !== i) {
      const ro = r * 3;
      const io = i * 3;
      outNorm[io] = outNorm[ro];
      outNorm[io + 1] = outNorm[ro + 1];
      outNorm[io + 2] = outNorm[ro + 2];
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
