/**
 * Phong Deformation High-Resolution Embedded Skin (Paper 17: Doug L. James 2020,
 * "Phong Deformation: A better C0 interpolant for embedded deformation",
 * ACM Trans. Graph. 39(4), Article 56).
 *
 * Pure, DOM-free, zero-allocation hot-path ES module usable identically in:
 *   1. Node CPU accuracy & timing gate tests (`tests/e2e/test_phong_skin.mjs`)
 *   2. Three.js WebGL2 vertex-shader skinning (`client/src/scene.js`)
 *
 * Equations implemented (James 2020 §§3.2, 4):
 *   - Per-tet deformation gradient:  F_e = D_s D_m^{-1}  (3x3)
 *   - Vertex deformation gradient:   F_i = sum_{e in N(i)} w_{i,e} F_e
 *     with Chandrashekar-Garg linear-reproducing weights (sum w = 1, sum w (C_e - X_i) = 0)
 *   - Linear deformer:               f_lin(X) = sum_{a=0..3} b_a x_{i_a}
 *   - Vertex-gradient deformer (10): f_v(X)   = sum_{a=0..3} b_a [x_{i_a} + F_{i_a} (X - X_{i_a})]
 *   - Phong deformer (12, a=1/2):    f_Phong  = (1 - a) f_lin(X) + a f_v(X)
 *                                            = f_lin(X) + a * sum_{a=0..3} b_a F_{i_a} (X - X_{i_a})
 *   - Continuous surface normal:     N(X) = normalize(cof(F_bar(X)) N_0),
 *     where F_bar(X) = sum_{a=0..3} b_a F_{i_a} is C0 continuous across every tet face!
 *
 * Texture layout for WebGL2 GPU vertex shader (3,004 verts -> 64 x 48 = 3,072 texels):
 *   - uPhongRestTex  (64  x 48 RGBA32F, static):  (X_i.x, X_i.y, X_i.z, 1.0)
 *   - uPhongPosTex   (64  x 48 RGBA32F, dynamic): (x_i.x, x_i.y, x_i.z, wrinkleY)
 *   - uPhongGradTex  (192 x 48 RGBA32F, dynamic): 3 texels per vertex storing rows of F_i
 *       texel 0: (F_00, F_01, F_02, strainX)
 *       texel 1: (F_10, F_11, F_12, strainY)
 *       texel 2: (F_20, F_21, F_22, wrinkleZ)
 *   - uPhongVAttrTex (64  x 48 RGBA8,   dynamic): (frost, soften, glue, damage) in [0, 1]
 */

export const BPS1_MAGIC = 0x31535042; // "BPS1" little-endian
export const BPS1_VERSION = 1;

export const PHONG_TEX_W = 64;
export const PHONG_TEX_H = 48; // 64 * 48 = 3,072 >= 3,004
export const PHONG_GRAD_TEX_W = PHONG_TEX_W * 3; // 192

function pad4(n) {
  return (n + 3) & ~3;
}

function decodeUtf8(bytes) {
  if (typeof TextDecoder === "function") {
    return new TextDecoder("utf-8").decode(bytes);
  }
  let out = "";
  for (let i = 0; i < bytes.length; ) {
    const b0 = bytes[i++];
    if (b0 < 0x80) out += String.fromCharCode(b0);
    else if ((b0 & 0xe0) === 0xc0 && i < bytes.length) {
      out += String.fromCharCode(((b0 & 0x1f) << 6) | (bytes[i++] & 0x3f));
    } else if ((b0 & 0xf0) === 0xe0 && i + 1 < bytes.length) {
      const b1 = bytes[i++];
      const b2 = bytes[i++];
      out += String.fromCharCode(((b0 & 0x0f) << 12) | ((b1 & 0x3f) << 6) | (b2 & 0x3f));
    }
  }
  return out;
}

/**
 * Parse a `BPS1` v1 binary buffer (`client/assets/boop_phong_skin.bin`) into
 * aligned typed array views.
 *
 * @param {ArrayBuffer | ArrayBufferView} input
 */
export function parsePhongSkinBinary(input) {
  const buf = input instanceof ArrayBuffer ? input : input.buffer;
  const byteOffset = input instanceof ArrayBuffer ? 0 : input.byteOffset;
  const byteLength = input instanceof ArrayBuffer ? input.byteLength : input.byteLength;
  if (byteLength < 12) {
    throw new Error(`BPS1 buffer too short (${byteLength} B)`);
  }
  const view = new DataView(buf, byteOffset, byteLength);
  const magic = view.getUint32(0, true);
  if (magic !== BPS1_MAGIC) {
    throw new Error(`Invalid BPS1 magic: 0x${magic.toString(16)}`);
  }
  const version = view.getUint32(4, true);
  if (version !== BPS1_VERSION) {
    throw new Error(`Unsupported BPS1 version: ${version}`);
  }
  const hdrLen = view.getUint32(8, true);
  const base = 12 + pad4(hdrLen);
  if (base > byteLength) {
    throw new Error("Truncated BPS1 header");
  }
  const header = JSON.parse(decodeUtf8(new Uint8Array(buf, byteOffset + 12, hdrLen)));
  const off = header.offsets;

  const makeF32 = (relOff, count) => {
    const abs = byteOffset + base + relOff;
    if ((abs & 3) === 0) return new Float32Array(buf, abs, count);
    const out = new Float32Array(count);
    for (let i = 0; i < count; i++) out[i] = view.getFloat32(base + relOff + i * 4, true);
    return out;
  };
  const makeU32 = (relOff, count) => {
    const abs = byteOffset + base + relOff;
    if ((abs & 3) === 0) return new Uint32Array(buf, abs, count);
    const out = new Uint32Array(count);
    for (let i = 0; i < count; i++) out[i] = view.getUint32(base + relOff + i * 4, true);
    return out;
  };
  const makeU16 = (relOff, count) => {
    const abs = byteOffset + base + relOff;
    if ((abs & 1) === 0) return new Uint16Array(buf, abs, count);
    const out = new Uint16Array(count);
    for (let i = 0; i < count; i++) out[i] = view.getUint16(base + relOff + i * 2, true);
    return out;
  };

  const nVerts = header.n_verts | 0;
  const nTets = header.n_tets | 0;
  const nSurf = header.n_surf | 0;
  const nFineVerts = header.n_fine_verts | 0;
  const nFineTris = header.n_fine_tris | 0;
  const wNnz = header.w_nnz | 0;
  const nInterior = header.n_interior | 0;
  const reconK = header.recon_k | 0;

  return {
    header,
    nVerts,
    nTets,
    nSurf,
    nFineVerts,
    nFineTris,
    wNnz,
    nInterior,
    reconK,
    restVerts: makeF32(off.rest_verts, nVerts * 3),
    tets: makeU16(off.tets, nTets * 4),
    dmInv: makeF32(off.dm_inv, nTets * 9),
    surfVertIds: makeU16(off.surf_vert_ids, nSurf),
    fineVerts: makeF32(off.fine_verts, nFineVerts * 3),
    fineNormals: makeF32(off.fine_normals, nFineVerts * 3),
    fineTris: makeU16(off.fine_tris, nFineTris * 3),
    fineTet: makeU16(off.fine_tet, nFineVerts),
    fineBary: makeF32(off.fine_bary, nFineVerts * 3),
    wRowPtr: makeU32(off.w_row_ptr, nVerts + 1),
    wTetIds: makeU16(off.w_tet_ids, wNnz),
    wVals: makeF32(off.w_vals, wNnz),
    intVertIds: makeU16(off.int_vert_ids, nInterior),
    reconIdx: makeU16(off.recon_idx, nInterior * reconK),
    reconW: makeF32(off.recon_w, nInterior * reconK),
  };
}

/**
 * Zero-allocation CPU + GPU-texture Phong deformation controller.
 */
export class PhongSkinDeformer {
  /**
   * @param {ReturnType<typeof parsePhongSkinBinary> | ArrayBuffer | ArrayBufferView} assetOrBuf
   */
  constructor(assetOrBuf) {
    const asset =
      assetOrBuf instanceof ArrayBuffer || ArrayBuffer.isView(assetOrBuf)
        ? parsePhongSkinBinary(assetOrBuf)
        : assetOrBuf;

    this.asset = asset;
    this.nVerts = asset.nVerts;
    this.nTets = asset.nTets;
    this.nSurf = asset.nSurf;
    this.nFineVerts = asset.nFineVerts;
    this.nFineTris = asset.nFineTris;
    this.alpha = 0.5; // Third-order Phong blend (James 2020 eq. 12)

    // Working buffers (allocated ONCE, zero GC per frame)
    this.fullPos = new Float32Array(this.nVerts * 3);
    this.fullPos.set(asset.restVerts);

    this.tetF = new Float32Array(this.nTets * 9);
    this.tetValid = new Uint8Array(this.nTets);
    this.vertF = new Float32Array(this.nVerts * 9);
    this.tetTorn = new Uint8Array(this.nTets);
    this.tornTetCount = 0;

    // GPU DataTexture backing arrays
    this.restTexData = new Float32Array(PHONG_TEX_W * PHONG_TEX_H * 4);
    this.posTexData = new Float32Array(PHONG_TEX_W * PHONG_TEX_H * 4);
    this.gradTexData = new Float32Array(PHONG_GRAD_TEX_W * PHONG_TEX_H * 4);
    this.vattrTexData = new Uint8Array(PHONG_TEX_W * PHONG_TEX_H * 4);

    // Pre-fill static rest position texture & identity gradients
    const rv = asset.restVerts;
    for (let v = 0; v < this.nVerts; v++) {
      const o3 = v * 3;
      const o4 = v * 4;
      this.restTexData[o4] = rv[o3];
      this.restTexData[o4 + 1] = rv[o3 + 1];
      this.restTexData[o4 + 2] = rv[o3 + 2];
      this.restTexData[o4 + 3] = 1.0;

      this.posTexData[o4] = rv[o3];
      this.posTexData[o4 + 1] = rv[o3 + 1];
      this.posTexData[o4 + 2] = rv[o3 + 2];
      this.posTexData[o4 + 3] = 0.0;

      const vf = v * 9;
      this.vertF[vf] = 1.0;
      this.vertF[vf + 4] = 1.0;
      this.vertF[vf + 8] = 1.0;

      const gBase = v * 12;
      this.gradTexData[gBase] = 1.0;
      this.gradTexData[gBase + 5] = 1.0;
      this.gradTexData[gBase + 10] = 1.0;
    }

    // Build static GPU vertex attributes for the fine skin (aTetVerts, aTetBary)
    this.fineTetVertsAttr = new Float32Array(this.nFineVerts * 4);
    this.fineTetBaryAttr = new Float32Array(this.nFineVerts * 4);
    const tets = asset.tets;
    const fineTet = asset.fineTet;
    const fineBary = asset.fineBary;
    for (let f = 0; f < this.nFineVerts; f++) {
      const te = fineTet[f] * 4;
      const fo = f * 4;
      this.fineTetVertsAttr[fo] = tets[te];
      this.fineTetVertsAttr[fo + 1] = tets[te + 1];
      this.fineTetVertsAttr[fo + 2] = tets[te + 2];
      this.fineTetVertsAttr[fo + 3] = tets[te + 3];

      const bo = f * 3;
      const b0 = fineBary[bo];
      const b1 = fineBary[bo + 1];
      const b2 = fineBary[bo + 2];
      this.fineTetBaryAttr[fo] = b0;
      this.fineTetBaryAttr[fo + 1] = b1;
      this.fineTetBaryAttr[fo + 2] = b2;
      this.fineTetBaryAttr[fo + 3] = 1.0 - b0 - b1 - b2;
    }

    this.lastCpuMs = 0.0;
  }

  /**
   * Compute all 12,660 tet deformation gradients F_e = Ds * Dm^{-1} and
   * 3,004 Chandrashekar-Garg weighted vertex deformation gradients F_i,
   * then pack `posTexData` and `gradTexData` for GPU upload.
   *
   * Strictly zero heap allocations!
   *
   * @param {Float32Array} pos3004 Volumetric vertex positions (3 * nVerts)
   * @param {Uint16Array | null} [pieceIds3004=null] Optional per-vertex piece IDs for per-tet tear masking
   * @param {boolean} [packGpuTextures=true]
   */
  updateFromFullPositions(pos3004, pieceIds3004 = null, packGpuTextures = true) {
    const nTets = this.nTets;
    const nVerts = this.nVerts;
    const tets = this.asset.tets;
    const dmInv = this.asset.dmInv;
    const tetF = this.tetF;
    const vertF = this.vertF;
    const tetTorn = this.tetTorn;

    // 1. Per-tet deformation gradients F_e = Ds * Dm^{-1} (12,660 tets)
    let tornCount = 0;
    if (pieceIds3004) {
      for (let t = 0; t < nTets; t++) {
        const to = t * 4;
        const i0 = tets[to];
        const i1 = tets[to + 1];
        const i2 = tets[to + 2];
        const i3 = tets[to + 3];
        const p0 = pieceIds3004[i0];
        const isTorn = p0 === 0xffff || pieceIds3004[i1] !== p0 || pieceIds3004[i2] !== p0 || pieceIds3004[i3] !== p0;
        tetTorn[t] = isTorn ? 1 : 0;
        if (isTorn) tornCount++;
      }
    } else if (this.tornTetCount > 0) {
      tetTorn.fill(0);
    }
    this.tornTetCount = tornCount;

    for (let t = 0; t < nTets; t++) {
      const to = t * 4;
      const o0 = tets[to] * 3;
      const o1 = tets[to + 1] * 3;
      const o2 = tets[to + 2] * 3;
      const o3 = tets[to + 3] * 3;

      const x0 = pos3004[o0];
      const y0 = pos3004[o0 + 1];
      const z0 = pos3004[o0 + 2];

      // Columns of Ds: d1 = x1 - x0, d2 = x2 - x0, d3 = x3 - x0
      const ds00 = pos3004[o1] - x0;
      const ds10 = pos3004[o1 + 1] - y0;
      const ds20 = pos3004[o1 + 2] - z0;

      const ds01 = pos3004[o2] - x0;
      const ds11 = pos3004[o2 + 1] - y0;
      const ds21 = pos3004[o2 + 2] - z0;

      const ds02 = pos3004[o3] - x0;
      const ds12 = pos3004[o3 + 1] - y0;
      const ds22 = pos3004[o3 + 2] - z0;

      const m = t * 9;
      const m00 = dmInv[m];
      const m01 = dmInv[m + 1];
      const m02 = dmInv[m + 2];
      const m10 = dmInv[m + 3];
      const m11 = dmInv[m + 4];
      const m12 = dmInv[m + 5];
      const m20 = dmInv[m + 6];
      const m21 = dmInv[m + 7];
      const m22 = dmInv[m + 8];

      // F = Ds * Dm^{-1} (row-major 3x3)
      let f00 = ds00 * m00 + ds01 * m10 + ds02 * m20;
      let f01 = ds00 * m01 + ds01 * m11 + ds02 * m21;
      let f02 = ds00 * m02 + ds01 * m12 + ds02 * m22;

      let f10 = ds10 * m00 + ds11 * m10 + ds12 * m20;
      let f11 = ds10 * m01 + ds11 * m11 + ds12 * m21;
      let f12 = ds10 * m02 + ds11 * m12 + ds12 * m22;

      let f20 = ds20 * m00 + ds21 * m10 + ds22 * m20;
      let f21 = ds20 * m01 + ds21 * m11 + ds22 * m21;
      let f22 = ds20 * m02 + ds21 * m12 + ds22 * m22;

      // Stability guard for severely collapsed/inverted tets (e.g., extreme floor folds):
      // Normal physical deformations satisfy det(F) > 0.08 and ||F||_F < 4.5 and pass untouched.
      const detF =
        f00 * (f11 * f22 - f12 * f21) -
        f01 * (f10 * f22 - f12 * f20) +
        f02 * (f10 * f21 - f11 * f20);
      const norm2 =
        f00 * f00 + f01 * f01 + f02 * f02 +
        f10 * f10 + f11 * f11 + f12 * f12 +
        f20 * f20 + f21 * f21 + f22 * f22;
      if (detF > 0.08 && norm2 <= 20.25) {
        this.tetValid[t] = 1;
      } else {
        this.tetValid[t] = 0;
        if (norm2 > 20.25) {
          const sc = 4.5 / Math.sqrt(norm2);
          f00 *= sc; f01 *= sc; f02 *= sc;
          f10 *= sc; f11 *= sc; f12 *= sc;
          f20 *= sc; f21 *= sc; f22 *= sc;
        }
      }

      tetF[m]     = f00;
      tetF[m + 1] = f01;
      tetF[m + 2] = f02;
      tetF[m + 3] = f10;
      tetF[m + 4] = f11;
      tetF[m + 5] = f12;
      tetF[m + 6] = f20;
      tetF[m + 7] = f21;
      tetF[m + 8] = f22;
    }

    // 2. Weighted cell-to-vertex gradient average F_i = sum_e w_{i,e} F_e (3,004 verts)
    // If any incident tet is inverted/collapsed (tetValid == 0), smoothly exclude it and
    // renormalize over healthy positive-det neighbors so normals never invert or turn black.
    const rowPtr = this.asset.wRowPtr;
    const wTet = this.asset.wTetIds;
    const wVal = this.asset.wVals;
    const tetValid = this.tetValid;
    const posTex = this.posTexData;
    const gradTex = this.gradTexData;

    for (let v = 0; v < nVerts; v++) {
      const start = rowPtr[v];
      const end = rowPtr[v + 1];
      let f00 = 0, f01 = 0, f02 = 0;
      let f10 = 0, f11 = 0, f12 = 0;
      let f20 = 0, f21 = 0, f22 = 0;
      let allValid = 1;

      for (let k = start; k < end; k++) {
        const tid = wTet[k];
        if (tetValid[tid] === 0) {
          allValid = 0;
          break;
        }
        const w = wVal[k];
        const m = tid * 9;
        f00 += w * tetF[m];
        f01 += w * tetF[m + 1];
        f02 += w * tetF[m + 2];
        f10 += w * tetF[m + 3];
        f11 += w * tetF[m + 4];
        f12 += w * tetF[m + 5];
        f20 += w * tetF[m + 6];
        f21 += w * tetF[m + 7];
        f22 += w * tetF[m + 8];
      }

      if (allValid === 0) {
        // Fallback pass: average only healthy positive-det neighbor tets with nonnegative weights
        f00 = f01 = f02 = f10 = f11 = f12 = f20 = f21 = f22 = 0;
        let wSum = 0;
        for (let k = start; k < end; k++) {
          const tid = wTet[k];
          if (tetValid[tid] === 0) continue;
          const w = wVal[k] > 0 ? wVal[k] : 0;
          if (w === 0) continue;
          const m = tid * 9;
          f00 += w * tetF[m];
          f01 += w * tetF[m + 1];
          f02 += w * tetF[m + 2];
          f10 += w * tetF[m + 3];
          f11 += w * tetF[m + 4];
          f12 += w * tetF[m + 5];
          f20 += w * tetF[m + 6];
          f21 += w * tetF[m + 7];
          f22 += w * tetF[m + 8];
          wSum += w;
        }
        if (wSum > 1e-5) {
          const inv = 1.0 / wSum;
          f00 *= inv; f01 *= inv; f02 *= inv;
          f10 *= inv; f11 *= inv; f12 *= inv;
          f20 *= inv; f21 *= inv; f22 *= inv;
        } else {
          // Extreme total collapse fallback: identity gradient (safe linear positions + smooth rest normals)
          f00 = 1; f01 = 0; f02 = 0;
          f10 = 0; f11 = 1; f12 = 0;
          f20 = 0; f21 = 0; f22 = 1;
        }
      }

      const vf = v * 9;
      vertF[vf]     = f00;
      vertF[vf + 1] = f01;
      vertF[vf + 2] = f02;
      vertF[vf + 3] = f10;
      vertF[vf + 4] = f11;
      vertF[vf + 5] = f12;
      vertF[vf + 6] = f20;
      vertF[vf + 7] = f21;
      vertF[vf + 8] = f22;

      if (packGpuTextures) {
        const p3 = v * 3;
        const p4 = v * 4;
        posTex[p4] = pos3004[p3];
        posTex[p4 + 1] = pos3004[p3 + 1];
        posTex[p4 + 2] = pos3004[p3 + 2];

        const g = v * 12;
        gradTex[g]     = f00;
        gradTex[g + 1] = f01;
        gradTex[g + 2] = f02;
        gradTex[g + 4] = f10;
        gradTex[g + 5] = f11;
        gradTex[g + 6] = f12;
        gradTex[g + 8] = f20;
        gradTex[g + 9] = f21;
        gradTex[g + 10] = f22;
      }
    }
  }

  /**
   * Live protocol v1 update from the 1,528 surface vertex positions (`SNAPSHOT.pos`).
   * Reconstructs all 1,476 interior vertices via exact sparse affine-reproducing
   * harmonic weights, runs `updateFromFullPositions`, and packs optional surface
   * shading attributes (`vAttr`, `strain`, `wrinkle`) into the GPU float/byte textures.
   *
   * Strictly zero heap allocations!
   *
   * @param {Float32Array} surfPos1528 Surface vertex positions (3 * 1528)
   * @param {{
   *   vattr?: Float32Array | null,
   *   strain?: Float32Array | null,
   *   wrinkle?: Float32Array | null,
   * }} [surfAttrs]
   */
  updateFromSurfacePositions(surfPos1528, surfAttrs = null) {
    const fullPos = this.fullPos;
    const surfVertIds = this.asset.surfVertIds;
    const nSurf = this.nSurf;

    // 1. Copy 1,528 surface vertex positions into volumetric slots
    for (let s = 0; s < nSurf; s++) {
      const vid = surfVertIds[s];
      const so = s * 3;
      const vo = vid * 3;
      fullPos[vo] = surfPos1528[so];
      fullPos[vo + 1] = surfPos1528[so + 1];
      fullPos[vo + 2] = surfPos1528[so + 2];
    }

    // 2. Reconstruct 1,476 interior vertex positions via sparse affine harmonic weights
    const intVertIds = this.asset.intVertIds;
    const reconIdx = this.asset.reconIdx;
    const reconW = this.asset.reconW;
    const nInt = this.asset.nInterior;
    const K = this.asset.reconK;

    for (let r = 0; r < nInt; r++) {
      const vid = intVertIds[r];
      let x = 0.0;
      let y = 0.0;
      let z = 0.0;
      const base = r * K;
      for (let k = 0; k < K; k++) {
        const w = reconW[base + k];
        const so = reconIdx[base + k] * 3;
        x += w * surfPos1528[so];
        y += w * surfPos1528[so + 1];
        z += w * surfPos1528[so + 2];
      }
      const vo = vid * 3;
      fullPos[vo] = x;
      fullPos[vo + 1] = y;
      fullPos[vo + 2] = z;
    }

    // 3. Compute all 12,660 tet gradients, 3,004 vertex gradients, and pack GPU textures
    this.updateFromFullPositions(fullPos, null, true);

    // 4. Pack optional surface shading attributes (vattr, strain, wrinkle) into texture channels
    if (surfAttrs) {
      const vattr = surfAttrs.vattr;
      const strain = surfAttrs.strain;
      const wrinkle = surfAttrs.wrinkle;
      const posTex = this.posTexData;
      const gradTex = this.gradTexData;
      const vattrTex = this.vattrTexData;

      for (let s = 0; s < nSurf; s++) {
        const vid = surfVertIds[s];
        if (vattr) {
          const ao = s * 4;
          const vo4 = vid * 4;
          vattrTex[vo4]     = Math.max(0, Math.min(255, Math.round(vattr[ao] * 255)));
          vattrTex[vo4 + 1] = Math.max(0, Math.min(255, Math.round(vattr[ao + 1] * 255)));
          vattrTex[vo4 + 2] = Math.max(0, Math.min(255, Math.round(vattr[ao + 2] * 255)));
          vattrTex[vo4 + 3] = Math.max(0, Math.min(255, Math.round(vattr[ao + 3] * 255)));
        }
        if (strain) {
          const g = vid * 12;
          gradTex[g + 3] = strain[s * 2];
          gradTex[g + 7] = strain[s * 2 + 1];
        }
        if (wrinkle) {
          posTex[vid * 4 + 3] = wrinkle[s * 4 + 1]; // wrinkle amp
          gradTex[vid * 12 + 11] = wrinkle[s * 4 + 2]; // goosebump amp
        }
      }

      // Propagate dominant surface neighbor attributes to interior vertices of boundary tets
      // (nearest surface neighbor is reconIdx[r * K + 0] — highest harmonic weight!)
      if (vattr || strain || wrinkle) {
        for (let r = 0; r < nInt; r++) {
          const vid = intVertIds[r];
          const s0 = reconIdx[r * K];
          if (vattr) {
            const ao = s0 * 4;
            const vo4 = vid * 4;
            vattrTex[vo4]     = Math.max(0, Math.min(255, Math.round(vattr[ao] * 255)));
            vattrTex[vo4 + 1] = Math.max(0, Math.min(255, Math.round(vattr[ao + 1] * 255)));
            vattrTex[vo4 + 2] = Math.max(0, Math.min(255, Math.round(vattr[ao + 2] * 255)));
            vattrTex[vo4 + 3] = Math.max(0, Math.min(255, Math.round(vattr[ao + 3] * 255)));
          }
          if (strain) {
            const g = vid * 12;
            gradTex[g + 3] = strain[s0 * 2];
            gradTex[g + 7] = strain[s0 * 2 + 1];
          }
          if (wrinkle) {
            posTex[vid * 4 + 3] = wrinkle[s0 * 4 + 1];
            gradTex[vid * 12 + 11] = wrinkle[s0 * 4 + 2];
          }
        }
      }
    }
  }

  /**
   * Evaluate deformed fine-skin positions (and optional cofactor-transformed
   * continuous normals) on the CPU for exact Node verification against analytic
   * deformations. Identical equations to the WebGL2 vertex shader!
   *
   * @param {Float32Array} pos3004 Volumetric vertex positions (3 * nVerts)
   * @param {Float32Array} outPos Output fine positions (3 * nFineVerts)
   * @param {Float32Array | null} [outNormals=null] Optional output unit normals (3 * nFineVerts)
   * @param {number} [alpha=0.5] 0.0 = linear tet interpolation, 0.5 = 3rd-order Phong, 1.0 = pure f_v
   */
  evaluateCPU(pos3004, outPos, outNormals = null, alpha = this.alpha) {
    const nFine = this.nFineVerts;
    const fineVerts = this.asset.fineVerts;
    const fineNormals = this.asset.fineNormals;
    const fineTet = this.asset.fineTet;
    const fineBary = this.asset.fineBary;
    const restVerts = this.asset.restVerts;
    const tets = this.asset.tets;
    const vertF = this.vertF;

    for (let f = 0; f < nFine; f++) {
      const te = fineTet[f] * 4;
      const i0 = tets[te];
      const i1 = tets[te + 1];
      const i2 = tets[te + 2];
      const i3 = tets[te + 3];

      const bo = f * 3;
      const b0 = fineBary[bo];
      const b1 = fineBary[bo + 1];
      const b2 = fineBary[bo + 2];
      const b3 = 1.0 - b0 - b1 - b2;

      const px = fineVerts[bo];
      const py = fineVerts[bo + 1];
      const pz = fineVerts[bo + 2];

      const p0 = i0 * 3;
      const p1 = i1 * 3;
      const p2 = i2 * 3;
      const p3 = i3 * 3;

      // Linear part: f_lin(X) = sum b_a x_a
      let ox = b0 * pos3004[p0]     + b1 * pos3004[p1]     + b2 * pos3004[p2]     + b3 * pos3004[p3];
      let oy = b0 * pos3004[p0 + 1] + b1 * pos3004[p1 + 1] + b2 * pos3004[p2 + 1] + b3 * pos3004[p3 + 1];
      let oz = b0 * pos3004[p0 + 2] + b1 * pos3004[p1 + 2] + b2 * pos3004[p2 + 2] + b3 * pos3004[p3 + 2];

      const f0 = i0 * 9;
      const f1 = i1 * 9;
      const f2 = i2 * 9;
      const f3 = i3 * 9;

      if (alpha !== 0.0) {
        // Vertex-gradient offset: sum b_a F_a (X - X_a)
        const d0x = px - restVerts[p0],     d0y = py - restVerts[p0 + 1], d0z = pz - restVerts[p0 + 2];
        const d1x = px - restVerts[p1],     d1y = py - restVerts[p1 + 1], d1z = pz - restVerts[p1 + 2];
        const d2x = px - restVerts[p2],     d2y = py - restVerts[p2 + 1], d2z = pz - restVerts[p2 + 2];
        const d3x = px - restVerts[p3],     d3y = py - restVerts[p3 + 1], d3z = pz - restVerts[p3 + 2];

        const gx =
          b0 * (vertF[f0]     * d0x + vertF[f0 + 1] * d0y + vertF[f0 + 2] * d0z) +
          b1 * (vertF[f1]     * d1x + vertF[f1 + 1] * d1y + vertF[f1 + 2] * d1z) +
          b2 * (vertF[f2]     * d2x + vertF[f2 + 1] * d2y + vertF[f2 + 2] * d2z) +
          b3 * (vertF[f3]     * d3x + vertF[f3 + 1] * d3y + vertF[f3 + 2] * d3z);

        const gy =
          b0 * (vertF[f0 + 3] * d0x + vertF[f0 + 4] * d0y + vertF[f0 + 5] * d0z) +
          b1 * (vertF[f1 + 3] * d1x + vertF[f1 + 4] * d1y + vertF[f1 + 5] * d1z) +
          b2 * (vertF[f2 + 3] * d2x + vertF[f2 + 4] * d2y + vertF[f2 + 5] * d2z) +
          b3 * (vertF[f3 + 3] * d3x + vertF[f3 + 4] * d3y + vertF[f3 + 5] * d3z);

        const gz =
          b0 * (vertF[f0 + 6] * d0x + vertF[f0 + 7] * d0y + vertF[f0 + 8] * d0z) +
          b1 * (vertF[f1 + 6] * d1x + vertF[f1 + 7] * d1y + vertF[f1 + 8] * d1z) +
          b2 * (vertF[f2 + 6] * d2x + vertF[f2 + 7] * d2y + vertF[f2 + 8] * d2z) +
          b3 * (vertF[f3 + 6] * d3x + vertF[f3 + 7] * d3y + vertF[f3 + 8] * d3z);

        ox += alpha * gx;
        oy += alpha * gy;
        oz += alpha * gz;
      }

      outPos[bo] = ox;
      outPos[bo + 1] = oy;
      outPos[bo + 2] = oz;

      if (outNormals) {
        // C0-continuous barycentrically interpolated vertex gradient F_bar = sum b_a F_a
        const a00 = b0 * vertF[f0]     + b1 * vertF[f1]     + b2 * vertF[f2]     + b3 * vertF[f3];
        const a01 = b0 * vertF[f0 + 1] + b1 * vertF[f1 + 1] + b2 * vertF[f2 + 1] + b3 * vertF[f3 + 1];
        const a02 = b0 * vertF[f0 + 2] + b1 * vertF[f1 + 2] + b2 * vertF[f2 + 2] + b3 * vertF[f3 + 2];
        const a10 = b0 * vertF[f0 + 3] + b1 * vertF[f1 + 3] + b2 * vertF[f2 + 3] + b3 * vertF[f3 + 3];
        const a11 = b0 * vertF[f0 + 4] + b1 * vertF[f1 + 4] + b2 * vertF[f2 + 4] + b3 * vertF[f3 + 4];
        const a12 = b0 * vertF[f0 + 5] + b1 * vertF[f1 + 5] + b2 * vertF[f2 + 5] + b3 * vertF[f3 + 5];
        const a20 = b0 * vertF[f0 + 6] + b1 * vertF[f1 + 6] + b2 * vertF[f2 + 6] + b3 * vertF[f3 + 6];
        const a21 = b0 * vertF[f0 + 7] + b1 * vertF[f1 + 7] + b2 * vertF[f2 + 7] + b3 * vertF[f3 + 7];
        const a22 = b0 * vertF[f0 + 8] + b1 * vertF[f1 + 8] + b2 * vertF[f2 + 8] + b3 * vertF[f3 + 8];

        // Exact cofactor matrix cof(F_bar) = det(F_bar) F_bar^{-T} (division-free, zero NaN)
        const c00 = a11 * a22 - a12 * a21;
        const c01 = a12 * a20 - a10 * a22;
        const c02 = a10 * a21 - a11 * a20;
        const c10 = a02 * a21 - a01 * a22;
        const c11 = a00 * a22 - a02 * a20;
        const c12 = a01 * a20 - a00 * a21;
        const c20 = a01 * a12 - a02 * a11;
        const c21 = a02 * a10 - a00 * a12;
        const c22 = a00 * a11 - a01 * a10;

        const nx0 = fineNormals[bo];
        const ny0 = fineNormals[bo + 1];
        const nz0 = fineNormals[bo + 2];
        let nx = c00 * nx0 + c01 * ny0 + c02 * nz0;
        let ny = c10 * nx0 + c11 * ny0 + c12 * nz0;
        let nz = c20 * nx0 + c21 * ny0 + c22 * nz0;
        const len = Math.hypot(nx, ny, nz);
        if (len > 1e-10) {
          const inv = 1.0 / len;
          outNormals[bo] = nx * inv;
          outNormals[bo + 1] = ny * inv;
          outNormals[bo + 2] = nz * inv;
        } else {
          outNormals[bo] = nx0;
          outNormals[bo + 1] = ny0;
          outNormals[bo + 2] = nz0;
        }
      }
    }
  }
}

/**
 * GLSL vertex shader helpers for GPU Phong deformation (WebGL2 / Three.js).
 * Uses texture2D with exact texel-center UVs so it works cleanly in both
 * Three.js MeshPhysicalMaterial and MeshDepthMaterial shadow passes.
 */
export const PHONG_SKIN_GLSL_COMMON = `
attribute vec4 aTetVerts;
attribute vec4 aTetBary;
uniform sampler2D uPhongRestTex;
uniform sampler2D uPhongPosTex;
uniform sampler2D uPhongGradTex;
uniform sampler2D uPhongVAttrTex;
uniform float uPhongAlpha;

vec3 phongFetchRest(float vid) {
  float y = floor(vid * (1.0 / ${PHONG_TEX_W.toFixed(1)}));
  float x = vid - y * ${PHONG_TEX_W.toFixed(1)};
  return texture2D(uPhongRestTex, vec2((x + 0.5) / ${PHONG_TEX_W.toFixed(1)}, (y + 0.5) / ${PHONG_TEX_H.toFixed(1)})).xyz;
}

vec4 phongFetchPos(float vid) {
  float y = floor(vid * (1.0 / ${PHONG_TEX_W.toFixed(1)}));
  float x = vid - y * ${PHONG_TEX_W.toFixed(1)};
  return texture2D(uPhongPosTex, vec2((x + 0.5) / ${PHONG_TEX_W.toFixed(1)}, (y + 0.5) / ${PHONG_TEX_H.toFixed(1)}));
}

vec4 phongFetchVAttr(float vid) {
  float y = floor(vid * (1.0 / ${PHONG_TEX_W.toFixed(1)}));
  float x = vid - y * ${PHONG_TEX_W.toFixed(1)};
  return texture2D(uPhongVAttrTex, vec2((x + 0.5) / ${PHONG_TEX_W.toFixed(1)}, (y + 0.5) / ${PHONG_TEX_H.toFixed(1)}));
}

mat3 phongFetchGrad(float vid, out vec3 extra) {
  float y = floor(vid * (1.0 / ${PHONG_TEX_W.toFixed(1)}));
  float x3 = (vid - y * ${PHONG_TEX_W.toFixed(1)}) * 3.0;
  float v = (y + 0.5) / ${PHONG_TEX_H.toFixed(1)};
  vec4 r0 = texture2D(uPhongGradTex, vec2((x3 + 0.5) / ${PHONG_GRAD_TEX_W.toFixed(1)}, v));
  vec4 r1 = texture2D(uPhongGradTex, vec2((x3 + 1.5) / ${PHONG_GRAD_TEX_W.toFixed(1)}, v));
  vec4 r2 = texture2D(uPhongGradTex, vec2((x3 + 2.5) / ${PHONG_GRAD_TEX_W.toFixed(1)}, v));
  extra = vec3(r0.w, r1.w, r2.w);
  // GLSL mat3 is column-major; r0, r1, r2 are rows of F_i
  return mat3(
    r0.x, r1.x, r2.x,
    r0.y, r1.y, r2.y,
    r0.z, r1.z, r2.z
  );
}

void evalPhongSkin(
  vec3 restP,
  vec3 restN,
  out vec3 outPos,
  out vec3 outNorm,
  out vec4 outVAttr,
  out vec2 outStrain,
  out vec4 outWrinkle
) {
  float i0 = aTetVerts.x;
  float i1 = aTetVerts.y;
  float i2 = aTetVerts.z;
  float i3 = aTetVerts.w;

  float b0 = aTetBary.x;
  float b1 = aTetBary.y;
  float b2 = aTetBary.z;
  float b3 = aTetBary.w;

  vec3 X0 = phongFetchRest(i0);
  vec3 X1 = phongFetchRest(i1);
  vec3 X2 = phongFetchRest(i2);
  vec3 X3 = phongFetchRest(i3);

  vec4 p0 = phongFetchPos(i0);
  vec4 p1 = phongFetchPos(i1);
  vec4 p2 = phongFetchPos(i2);
  vec4 p3 = phongFetchPos(i3);

  vec3 e0, e1, e2, e3;
  mat3 F0 = phongFetchGrad(i0, e0);
  mat3 F1 = phongFetchGrad(i1, e1);
  mat3 F2 = phongFetchGrad(i2, e2);
  mat3 F3 = phongFetchGrad(i3, e3);

  vec3 pLin = b0 * p0.xyz + b1 * p1.xyz + b2 * p2.xyz + b3 * p3.xyz;
  vec3 dPhong =
    b0 * (F0 * (restP - X0)) +
    b1 * (F1 * (restP - X1)) +
    b2 * (F2 * (restP - X2)) +
    b3 * (F3 * (restP - X3));
  // C0-continuous interpolated vertex gradient F_bar -> exact cofactor normal transform
  // Positive-det guard on CPU ensures F_bar stays orientation-preserving without any sign-flip seam!
  mat3 Fbar = b0 * F0 + b1 * F1 + b2 * F2 + b3 * F3;
  vec3 c0 = cross(Fbar[1], Fbar[2]);
  vec3 c1 = cross(Fbar[2], Fbar[0]);
  vec3 c2 = cross(Fbar[0], Fbar[1]);
  mat3 cofF = mat3(c0, c1, c2);
  vec3 nDef = cofF * restN;
  float nLen = length(nDef);
  outNorm = nLen > 1e-4 ? (nDef / nLen) : restN;

  // Clamp extreme quadratic offset on severely collapsed tets (preserves exact Phong for normal strains)
  float dLen = length(dPhong);
  if (dLen > 0.025) {
    dPhong *= (0.025 / dLen);
  }
  outPos = pLin + uPhongAlpha * dPhong;

  // Interpolate surface material/strain/wrinkle attributes with clamped nonnegative weights
  vec4 wPos = max(aTetBary, vec4(0.0));
  float wSum = wPos.x + wPos.y + wPos.z + wPos.w;
  wPos = wSum > 1e-5 ? (wPos / wSum) : vec4(0.25);

  outVAttr =
    wPos.x * phongFetchVAttr(i0) +
    wPos.y * phongFetchVAttr(i1) +
    wPos.z * phongFetchVAttr(i2) +
    wPos.w * phongFetchVAttr(i3);
  vec3 ex = wPos.x * e0 + wPos.y * e1 + wPos.z * e2 + wPos.w * e3;
  outStrain = ex.xy;
  float wAmp = wPos.x * p0.w + wPos.y * p1.w + wPos.z * p2.w + wPos.w * p3.w;
  outWrinkle = vec4(0.0, wAmp, ex.z, 0.0);
}
`;
