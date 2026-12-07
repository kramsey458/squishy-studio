/**
 * WebGpuNedoSolver: Real-time neural soft-body FEM + contact + DAT solver on WebGPU.
 *
 * Runs NeDO's LearnedOptimizer(width=96, depth=1), Stable Neo-Hookean tet elasticity,
 * analytic room/plate contact + friction, one-pass sphere-culled self-contact detection,
 * and Divide-and-Truncate (DAT) projection fully GPU-resident in a single command buffer.
 */

import {
  SHADER_DAT,
  SHADER_DAT_DISPATCH,
  SHADER_NN_FINISH,
  SHADER_PREPARE_FINISH,
  SHADER_SELF_CONTACT_DETECT,
  SHADER_SELF_CONTACT_GRAD,
  SHADER_TET_FORCES,
  SHADER_VERTEX_GRAD_REDUCE,
  makeNnEncodeShader,
  makeNnUpdateShader,
} from "./shaders.js";

export const MATERIAL_PRESETS = Object.freeze({
  jelly:  { youngModulus: 25000,  poissonRatio: 0.4, density: 1000, friction: 0.6 },
  gummy:  { youngModulus: 80000,  poissonRatio: 0.4, density: 1000, friction: 0.6 },
  rubber: { youngModulus: 200000, poissonRatio: 0.4, density: 1000, friction: 0.6 },
  dough:  { youngModulus: 400000, poissonRatio: 0.4, density: 1000, friction: 0.6 },
});

export function lameFromPreset(youngModulus, poissonRatio = 0.4, lameShift = true) {
  const mu = youngModulus / (2.0 * (1.0 + poissonRatio));
  const lam = (youngModulus * poissonRatio) / ((1.0 + poissonRatio) * (1.0 - 2.0 * poissonRatio));
  return { mu, lam: lameShift ? lam + mu : lam };
}

function sliceArray(buf, info) {
  const Ctor = info.dtype === "uint32" ? Uint32Array : Float32Array;
  return new Ctor(buf, info.byteOffset, info.byteLength / Ctor.BYTES_PER_ELEMENT);
}

function packVec3ToVec4(src3, n, wFill = null) {
  const out = new Float32Array(n * 4);
  for (let i = 0; i < n; i++) {
    out[i * 4] = src3[i * 3];
    out[i * 4 + 1] = src3[i * 3 + 1];
    out[i * 4 + 2] = src3[i * 3 + 2];
    out[i * 4 + 3] = wFill ? wFill[i] : 0.0;
  }
  return out;
}

function unpackVec4ToVec3(src4, n) {
  const out = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    out[i * 3] = src4[i * 4];
    out[i * 3 + 1] = src4[i * 4 + 1];
    out[i * 3 + 2] = src4[i * 4 + 2];
  }
  return out;
}

export class WebGpuNedoSolver {
  /**
   * @param {GPUDevice} device
   * @param {object} meshMeta - parsed boop_mesh.json
   * @param {ArrayBuffer} meshBin - boop_mesh.bin
   * @param {ArrayBuffer} weightsFp32Bin - nedo_weights.bin (454,688 B)
   * @param {object} [opts]
   */
  constructor(device, meshMeta, meshBin, weightsFp32Bin, opts = {}) {
    this.device = device;
    this.meshMeta = meshMeta;
    this.useF16 = Boolean(opts.useF16 && device.features.has("shader-f16") && opts.weightsFp16Bin);
    this.hasTimestamp = device.features.has("timestamp-query");

    this.nVerts = meshMeta.n_verts;
    this.nTets = meshMeta.n_tets;
    this.nFaces = meshMeta.n_faces;
    this.nSurfEdges = meshMeta.n_surf_edges;
    this.nSurfVerts = meshMeta.n_surf_verts;
    this.nStatWg = Math.ceil(this.nVerts / 64);
    this.nnBm = this.useF16 ? 32 : 16;
    this.nPoolWg = Math.ceil(this.nVerts / this.nnBm);
    this.maxPairs = opts.maxPairs || 131072; // 131k VT + 131k EE pairs

    // Original-order permutations (solver runs in Morton order)
    this.perm = new Uint32Array(sliceArray(meshBin, meshMeta.arrays.perm));
    this.invPerm = new Uint32Array(sliceArray(meshBin, meshMeta.arrays.inv_perm));
    this.restMorton = new Float32Array(sliceArray(meshBin, meshMeta.arrays.rest));
    this.vertexMass = new Float32Array(sliceArray(meshBin, meshMeta.arrays.vertex_mass));
    this.facesMorton = new Uint32Array(sliceArray(meshBin, meshMeta.arrays.faces));

    // Solver parameters
    this.config = {
      dt: opts.dt ?? (1.0 / 300.0),
      gravity: opts.gravity ?? 9.81,
      mu: meshMeta.mu,
      lam: meshMeta.lam,
      dampingRate: opts.dampingRate ?? 0.0,
      minLogScale: Math.log(opts.stepScaleFloor ?? 1.0e-6),
      initialLogScale: Math.log(opts.initialScale ?? 1.0e-4),
      bodyRadius: opts.bodyRadius ?? 0.002,
      bodyK: opts.bodyK ?? 10000.0,
      friction: opts.friction ?? 0.6,
      frictionEps: opts.frictionEps ?? 0.01,
      selfRadius: opts.selfRadius ?? 0.002,
      selfK: opts.selfK ?? 1000.0,
      floorY: opts.floorY ?? 0.0,
      ceilY: opts.ceilY ?? 2.0,
      roomHx: opts.roomHx ?? 1.4,
      roomHz: opts.roomHz ?? 1.0,
      enableRoom: opts.enableRoom ? 1 : 0,
      enableSelfContact: opts.enableSelfContact ? 1 : 0,
      predictorGravity: opts.predictorGravity !== false ? 1 : 0,
      enableDat: opts.enableDat ? 1 : 0,
      queryRadius: opts.queryRadius ?? 0.02,
      datGamma: opts.datGamma ?? 0.85,
      predictorDatRounds: opts.predictorDatRounds ?? 2,
      grabTarget: [0, 0, 0, 0],
      grabAnchor: [0, 0, 0, 0],
      plate: [0, 2.0, 0.0, 0.0],
    };

    this._createBuffers(meshBin, weightsFp32Bin, opts.weightsFp16Bin || null);
    this._createPipelines();
    this._createBindGroups();
    this._writeParams();
  }

  _makeBuffer(size, usage, data = null) {
    const aligned = Math.max(16, Math.ceil(size / 16) * 16);
    const buf = this.device.createBuffer({
      size: aligned,
      usage,
      mappedAtCreation: data !== null,
    });
    if (data !== null) {
      const dst = new Uint8Array(buf.getMappedRange());
      const src = data instanceof ArrayBuffer
        ? new Uint8Array(data)
        : new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
      dst.set(src);
      buf.unmap();
    }
    return buf;
  }

  _createBuffers(meshBin, weightsFp32Bin, weightsFp16Bin) {
    const S = GPUBufferUsage.STORAGE;
    const SRC = GPUBufferUsage.COPY_SRC;
    const DST = GPUBufferUsage.COPY_DST;
    const IND = GPUBufferUsage.INDIRECT;
    const a = this.meshMeta.arrays;

    // Uniform params (176 bytes = 44 u32/f32)
    this.paramsBuf = this._makeBuffer(176, GPUBufferUsage.UNIFORM | DST);
    this._paramsRaw = new ArrayBuffer(176);
    this._paramsU32 = new Uint32Array(this._paramsRaw);
    this._paramsF32 = new Float32Array(this._paramsRaw);

    // Network weights (FP32 always needed for scale_head; FP16 optional for encode/update)
    this.weightsFp32Buf = this._makeBuffer(weightsFp32Bin.byteLength, S | DST, weightsFp32Bin);
    this.weightsMainBuf = this.useF16
      ? this._makeBuffer(weightsFp16Bin.byteLength, S | DST, weightsFp16Bin)
      : this.weightsFp32Buf;

    // Static tet geometry
    const tets = sliceArray(meshBin, a.tets);
    const dmInv = sliceArray(meshBin, a.tet_dm_inv);
    const vol = sliceArray(meshBin, a.tet_vol);
    const tetRest = new Float32Array(this.nTets * 12);
    for (let t = 0; t < this.nTets; t++) {
      const d = t * 9;
      const o = t * 12;
      tetRest[o]     = dmInv[d];     tetRest[o + 1] = dmInv[d + 1]; tetRest[o + 2] = dmInv[d + 2]; tetRest[o + 3] = vol[t];
      tetRest[o + 4] = dmInv[d + 3]; tetRest[o + 5] = dmInv[d + 4]; tetRest[o + 6] = dmInv[d + 5]; tetRest[o + 7] = 0.0;
      tetRest[o + 8] = dmInv[d + 6]; tetRest[o + 9] = dmInv[d + 7]; tetRest[o + 10] = dmInv[d + 8]; tetRest[o + 11] = 0.0;
    }
    this.tetsBuf = this._makeBuffer(tets.byteLength, S, tets);
    this.tetRestBuf = this._makeBuffer(tetRest.byteLength, S, tetRest);

    // Packed CSR: vertex -> incident (tet*4 + corner)
    const vTetPtr = sliceArray(meshBin, a.v_tet_ptr);
    const vTetSlots = sliceArray(meshBin, a.v_tet_slots);
    const vTetCsr = new Uint32Array(vTetPtr.length + vTetSlots.length);
    vTetCsr.set(vTetPtr, 0);
    vTetCsr.set(vTetSlots, vTetPtr.length);
    this.vTetCsrBuf = this._makeBuffer(vTetCsr.byteLength, S, vTetCsr);

    // Packed CSR: 1-ring graph
    const gPtr = sliceArray(meshBin, a.graph_row_ptr);
    const gNb = sliceArray(meshBin, a.graph_neighbors);
    const graphCsr = new Uint32Array(gPtr.length + gNb.length);
    graphCsr.set(gPtr, 0);
    graphCsr.set(gNb, gPtr.length);
    this.graphCsrBuf = this._makeBuffer(graphCsr.byteLength, S, graphCsr);

    // Packed surface topology: faces + surf_edges + surf_verts
    const faces = sliceArray(meshBin, a.faces);
    const surfEdges = sliceArray(meshBin, a.surf_edges);
    const surfVerts = sliceArray(meshBin, a.surf_verts);
    const surfTopo = new Uint32Array(faces.length + surfEdges.length + surfVerts.length);
    surfTopo.set(faces, 0);
    surfTopo.set(surfEdges, faces.length);
    surfTopo.set(surfVerts, faces.length + surfEdges.length);
    this.surfTopoBuf = this._makeBuffer(surfTopo.byteLength, S, surfTopo);

    // Dynamic vertex state buffers (vec4<f32> per vertex)
    const v4Bytes = this.nVerts * 16;
    const rest4 = packVec3ToVec4(this.restMorton, this.nVerts, null);
    const inertialInit = packVec3ToVec4(this.restMorton, this.nVerts, this.vertexMass);
    this.x0Buf = this._makeBuffer(v4Bytes, S | SRC | DST, rest4);
    this.velBuf = this._makeBuffer(v4Bytes, S | SRC | DST);
    this.inertialBuf = this._makeBuffer(v4Bytes, S | SRC | DST, inertialInit);
    this.xCandBuf = this._makeBuffer(v4Bytes, S | SRC | DST, rest4);
    this.xRefBuf = this._makeBuffer(v4Bytes, S | SRC | DST, rest4);
    this.gradBuf = this._makeBuffer(v4Bytes, S | SRC | DST);
    this.lastGradBuf = this._makeBuffer(v4Bytes, S | SRC | DST);
    this.lastUpdBuf = this._makeBuffer(v4Bytes, S | SRC | DST);
    this.dirOrDispBuf = this._makeBuffer(v4Bytes, S | SRC | DST);

    // Scratch buffers for FEM + NN
    this.tetGradBuf = this._makeBuffer(this.nTets * 4 * 16, S);
    this.contactGradBuf = this._makeBuffer(this.nVerts * 3 * 4, S | DST);
    // stat_and_ls: [0..nStatWg-1] = stat vec4, [nStatWg] = log_scale vec4
    const statLsInit = new Float32Array((this.nStatWg + 1) * 4);
    statLsInit[this.nStatWg * 4] = this.config.initialLogScale;
    statLsInit[this.nStatWg * 4 + 1] = this.config.initialLogScale;
    statLsInit[this.nStatWg * 4 + 2] = this.config.initialLogScale;
    this.statAndLsBuf = this._makeBuffer(statLsInit.byteLength, S | SRC | DST, statLsInit);

    const actElemBytes = this.useF16 ? 2 : 4;
    this.h0Buf = this._makeBuffer(this.nVerts * 96 * actElemBytes, S);
    this.vBuf = this._makeBuffer(this.nVerts * 96 * actElemBytes, S);
    this.poolPartialsBuf = this._makeBuffer(this.nPoolWg * 96 * 4, S);

    // Self-contact & DAT buffers (pairCountsBuf and indirectArgsBuf strictly separated!)
    this.faceSpheresBuf = this._makeBuffer(this.nFaces * 16, S);
    this.edgeSpheresBuf = this._makeBuffer(this.nSurfEdges * 16, S);
    this.pairsBuf = this._makeBuffer(this.maxPairs * 2 * 8, S | SRC);
    this.fractionsBuf = this._makeBuffer((this.nVerts + 4) * 4, S | SRC | DST);
    this.pairCountsBuf = this._makeBuffer(8 * 4, S | SRC | DST);
    this.indirectArgsBuf = this._makeBuffer(16 * 4, S | IND | SRC | DST);

    // Staging readback buffers
    this.readVertsBuf = this._makeBuffer(v4Bytes, GPUBufferUsage.MAP_READ | DST);
    this.readSmallBuf = this._makeBuffer(1024, GPUBufferUsage.MAP_READ | DST);

    if (this.hasTimestamp) {
      this.maxTimestamps = 64;
      this.querySet = this.device.createQuerySet({ type: "timestamp", count: this.maxTimestamps });
      this.tsResolveBuf = this._makeBuffer(this.maxTimestamps * 8, GPUBufferUsage.QUERY_RESOLVE | SRC);
      this.tsReadBuf = this._makeBuffer(this.maxTimestamps * 8, GPUBufferUsage.MAP_READ | DST);
    }
  }

  _makeLayout(types) {
    return this.device.createBindGroupLayout({
      entries: types.map((t, i) => ({
        binding: i,
        visibility: GPUShaderStage.COMPUTE,
        buffer: { type: t },
      })),
    });
  }

  _createPipelines() {
    const dev = this.device;
    const makePipelines = (code, layoutTypes, entryPoints) => {
      const bgl = this._makeLayout(layoutTypes);
      const pl = dev.createPipelineLayout({ bindGroupLayouts: [bgl] });
      const mod = dev.createShaderModule({ code });
      const out = { bgl };
      for (const ep of entryPoints) {
        out[ep] = dev.createComputePipeline({ layout: pl, compute: { module: mod, entryPoint: ep } });
      }
      return out;
    };

    const U = "uniform";
    const R = "read-only-storage";
    const RW = "storage";

    this.pPrepFin = makePipelines(SHADER_PREPARE_FINISH, [U, RW, RW, RW, RW, RW], ["prepare_substep", "finish_substep"]);
    this.pTet = makePipelines(SHADER_TET_FORCES, [U, R, R, R, RW], ["tet_forces"]);
    this.pVGrad = makePipelines(SHADER_VERTEX_GRAD_REDUCE, [U, R, R, R, R, R, RW, RW, RW], ["vertex_grad_reduce", "grad_reduce_only"]);
    this.pEnc = makePipelines(makeNnEncodeShader(this.useF16), [U, R, R, R, R, R, RW, RW], ["nn_encode"]);
    this.pUpd = makePipelines(makeNnUpdateShader(this.useF16), [U, R, R, R, R, RW, RW], ["nn_update"]);
    this.pFin = makePipelines(SHADER_NN_FINISH, [U, R, RW, R, RW, R, RW, RW, RW], ["nn_finish"]);
    this.pDetect = makePipelines(SHADER_SELF_CONTACT_DETECT, [U, R, R, RW, RW, RW, RW], [
      "build_surf_spheres", "detect_vt_onepass", "detect_ee_onepass",
    ]);
    this.pScGrad = makePipelines(SHADER_SELF_CONTACT_GRAD, [U, R, R, R, R, R, RW], [
      "self_contact_vt_grad", "self_contact_ee_grad",
    ]);
    this.pDat = makePipelines(SHADER_DAT, [U, RW, RW, R, RW, R, R, RW, R], [
      "dat_init", "dat_vt_truncate", "dat_ee_truncate",
      "dat_apply_iter", "dat_apply_predictor",
    ]);
    this.pDatDisp = makePipelines(SHADER_DAT_DISPATCH, [U, R, RW, R, RW, RW], [
      "dat_prepare_refresh", "dat_update_pair_indirect",
    ]);
  }

  _createBindGroups() {
    const dev = this.device;
    const mk = (bgl, bufs) => dev.createBindGroup({
      layout: bgl,
      entries: bufs.map((buffer, i) => ({ binding: i, resource: { buffer } })),
    });

    this.bgPrepFin = mk(this.pPrepFin.bgl, [
      this.paramsBuf, this.x0Buf, this.velBuf, this.inertialBuf, this.xCandBuf, this.dirOrDispBuf,
    ]);
    this.bgTet = mk(this.pTet.bgl, [
      this.paramsBuf, this.xCandBuf, this.tetsBuf, this.tetRestBuf, this.tetGradBuf,
    ]);
    this.bgVGrad = mk(this.pVGrad.bgl, [
      this.paramsBuf, this.xCandBuf, this.x0Buf, this.inertialBuf, this.vTetCsrBuf,
      this.tetGradBuf, this.contactGradBuf, this.gradBuf, this.statAndLsBuf,
    ]);
    this.bgEnc = mk(this.pEnc.bgl, [
      this.paramsBuf, this.gradBuf, this.lastGradBuf, this.lastUpdBuf,
      this.statAndLsBuf, this.weightsMainBuf, this.h0Buf, this.vBuf,
    ]);
    this.bgUpd = mk(this.pUpd.bgl, [
      this.paramsBuf, this.vBuf, this.graphCsrBuf, this.h0Buf,
      this.weightsMainBuf, this.poolPartialsBuf, this.dirOrDispBuf,
    ]);
    this.bgFin = mk(this.pFin.bgl, [
      this.paramsBuf, this.poolPartialsBuf, this.dirOrDispBuf, this.weightsFp32Buf,
      this.statAndLsBuf, this.gradBuf, this.lastGradBuf, this.lastUpdBuf, this.xCandBuf,
    ]);
    this.bgDetect = mk(this.pDetect.bgl, [
      this.paramsBuf, this.xRefBuf, this.surfTopoBuf, this.faceSpheresBuf,
      this.edgeSpheresBuf, this.pairsBuf, this.pairCountsBuf,
    ]);
    this.bgScGrad = mk(this.pScGrad.bgl, [
      this.paramsBuf, this.xCandBuf, this.x0Buf, this.surfTopoBuf,
      this.pairsBuf, this.pairCountsBuf, this.contactGradBuf,
    ]);
    this.bgDat = mk(this.pDat.bgl, [
      this.paramsBuf, this.xCandBuf, this.dirOrDispBuf, this.xRefBuf,
      this.lastUpdBuf, this.surfTopoBuf, this.pairsBuf, this.fractionsBuf, this.pairCountsBuf,
    ]);
    this.bgDatDisp = mk(this.pDatDisp.bgl, [
      this.paramsBuf, this.xCandBuf, this.xRefBuf, this.fractionsBuf,
      this.pairCountsBuf, this.indirectArgsBuf,
    ]);
  }

  _writeParams() {
    const c = this.config;
    const u = this._paramsU32;
    const f = this._paramsF32;
    const damping = c.dampingRate > 0 ? Math.exp(-c.dampingRate * c.dt) : 1.0;
    const datRadius = c.datGamma * c.queryRadius * 0.5;

    u[0] = this.nVerts;
    u[1] = this.nTets;
    u[2] = this.nStatWg;
    u[3] = this.nPoolWg;

    f[4] = c.dt;
    f[5] = c.gravity;
    f[6] = c.mu;
    f[7] = c.lam;

    f[8] = damping;
    f[9] = c.minLogScale;
    f[10] = c.bodyRadius;
    f[11] = c.bodyK;

    f[12] = c.friction;
    f[13] = c.frictionEps * c.dt;
    f[14] = c.selfRadius;
    f[15] = c.selfK;

    f[16] = c.floorY;
    f[17] = c.ceilY;
    f[18] = c.roomHx;
    f[19] = c.roomHz;

    u[20] = c.enableRoom ? 1 : 0;
    u[21] = c.enableSelfContact ? 1 : 0;
    u[22] = c.predictorGravity ? 1 : 0;
    u[23] = c.enableDat ? 1 : 0;

    f[24] = c.queryRadius;
    f[25] = c.datGamma;
    f[26] = datRadius;
    f[27] = datRadius * (1.0 - 1.0e-6);

    u[28] = this.nFaces;
    u[29] = this.nSurfEdges;
    u[30] = this.nSurfVerts;
    u[31] = this.maxPairs;

    f[32] = c.grabTarget[0]; f[33] = c.grabTarget[1]; f[34] = c.grabTarget[2]; f[35] = c.grabTarget[3];
    f[36] = c.grabAnchor[0]; f[37] = c.grabAnchor[1]; f[38] = c.grabAnchor[2]; f[39] = c.grabAnchor[3];
    f[40] = c.plate[0];      f[41] = c.plate[1];      f[42] = c.plate[2];      f[43] = c.plate[3];

    this.device.queue.writeBuffer(this.paramsBuf, 0, this._paramsRaw);
  }

  setConfig(changes) {
    Object.assign(this.config, changes);
    this._writeParams();
  }

  setMaterial(presetNameOrObj) {
    const p = typeof presetNameOrObj === "string" ? MATERIAL_PRESETS[presetNameOrObj] : presetNameOrObj;
    const { mu, lam } = lameFromPreset(p.youngModulus, p.poissonRatio ?? 0.4, true);
    this.config.mu = mu;
    this.config.lam = lam;
    if (p.friction !== undefined) this.config.friction = p.friction;
    this._writeParams();
  }

  /**
   * Set positions and velocities (in solver Morton order) and reset optimizer history.
   */
  setStateMorton(pos3, vel3, { pinned = null, logScale = null } = {}) {
    const q = this.device.queue;
    const x4 = packVec3ToVec4(pos3, this.nVerts, pinned);
    const v4 = packVec3ToVec4(vel3, this.nVerts, null);
    const zeros = new Float32Array(this.nVerts * 4);
    q.writeBuffer(this.x0Buf, 0, x4);
    q.writeBuffer(this.xCandBuf, 0, x4);
    q.writeBuffer(this.xRefBuf, 0, x4);
    q.writeBuffer(this.velBuf, 0, v4);
    q.writeBuffer(this.lastGradBuf, 0, zeros);
    q.writeBuffer(this.lastUpdBuf, 0, zeros);
    q.writeBuffer(this.contactGradBuf, 0, new Uint32Array(this.nVerts * 3));
    const lsVal = logScale ?? [this.config.initialLogScale, this.config.initialLogScale, this.config.initialLogScale];
    q.writeBuffer(this.statAndLsBuf, this.nStatWg * 16, new Float32Array([lsVal[0], lsVal[1], lsVal[2], 0]));
    q.writeBuffer(this.pairCountsBuf, 0, new Uint32Array(8));
    q.writeBuffer(this.indirectArgsBuf, 0, new Uint32Array(16));
  }

  /**
   * Set positions and velocities in original mesh vertex order (applies Morton permutation).
   */
  setStateOriginal(posOrig3, velOrig3, opts = {}) {
    const n = this.nVerts;
    const pm = new Float32Array(n * 3);
    const vm = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      const src = this.perm[i];
      pm[i * 3] = posOrig3[src * 3];
      pm[i * 3 + 1] = posOrig3[src * 3 + 1];
      pm[i * 3 + 2] = posOrig3[src * 3 + 2];
      vm[i * 3] = velOrig3[src * 3];
      vm[i * 3 + 1] = velOrig3[src * 3 + 1];
      vm[i * 3 + 2] = velOrig3[src * 3 + 2];
    }
    this.setStateMorton(pm, vm, opts);
  }

  // ---- Low-level pass encoders ----

  _encodeForceDetect(pass) {
    // Copy x_cand -> x_ref (via refresh=1 trick) or direct build_surf_spheres + detect
    pass.setPipeline(this.pDetect.build_surf_spheres);
    pass.setBindGroup(0, this.bgDetect);
    pass.dispatchWorkgroups(Math.ceil(Math.max(this.nFaces, this.nSurfEdges) / 64));

    pass.setPipeline(this.pDetect.detect_vt_onepass);
    pass.setBindGroup(0, this.bgDetect);
    pass.dispatchWorkgroups(Math.ceil(this.nSurfVerts / 64));

    pass.setPipeline(this.pDetect.detect_ee_onepass);
    pass.setBindGroup(0, this.bgDetect);
    pass.dispatchWorkgroups(Math.ceil(this.nSurfEdges / 64));

    pass.setPipeline(this.pDatDisp.dat_update_pair_indirect);
    pass.setBindGroup(0, this.bgDatDisp);
    pass.dispatchWorkgroups(1);
  }

  _encodeDatProject(pass, isPredictor) {
    const wgV = this.nStatWg;
    pass.setPipeline(this.pDat.dat_init);
    pass.setBindGroup(0, this.bgDat);
    pass.dispatchWorkgroups(wgV);

    pass.setPipeline(this.pDat.dat_vt_truncate);
    pass.setBindGroup(0, this.bgDat);
    pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 0);

    pass.setPipeline(this.pDat.dat_ee_truncate);
    pass.setBindGroup(0, this.bgDat);
    pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 12);

    pass.setPipeline(isPredictor ? this.pDat.dat_apply_predictor : this.pDat.dat_apply_iter);
    pass.setBindGroup(0, this.bgDat);
    pass.dispatchWorkgroups(wgV);

    pass.setPipeline(this.pDatDisp.dat_prepare_refresh);
    pass.setBindGroup(0, this.bgDatDisp);
    pass.dispatchWorkgroups(wgV);

    // Conditional GPU-resident re-detection (0 workgroups when refresh == 0!)
    pass.setPipeline(this.pDetect.build_surf_spheres);
    pass.setBindGroup(0, this.bgDetect);
    pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 48);

    pass.setPipeline(this.pDetect.detect_vt_onepass);
    pass.setBindGroup(0, this.bgDetect);
    pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 24);

    pass.setPipeline(this.pDetect.detect_ee_onepass);
    pass.setBindGroup(0, this.bgDetect);
    pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 36);

    pass.setPipeline(this.pDatDisp.dat_update_pair_indirect);
    pass.setBindGroup(0, this.bgDatDisp);
    pass.dispatchWorkgroups(1);
  }

  _encodeIteration(pass) {
    const wgTet = Math.ceil(this.nTets / 64);
    const wgV = this.nStatWg;
    const wgNn = this.nPoolWg;

    // 1. Tet elasticity forces (atomic-free per-tet output)
    pass.setPipeline(this.pTet.tet_forces);
    pass.setBindGroup(0, this.bgTet);
    pass.dispatchWorkgroups(wgTet);

    // 1b. Optional self-contact gradient
    if (this.config.enableSelfContact) {
      pass.setPipeline(this.pScGrad.self_contact_vt_grad);
      pass.setBindGroup(0, this.bgScGrad);
      pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 0);

      pass.setPipeline(this.pScGrad.self_contact_ee_grad);
      pass.setBindGroup(0, this.bgScGrad);
      pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 12);
    }

    // 2. Fused vertex gradient gather + inertia + gravity + analytic room + fused_reduce
    pass.setPipeline(this.pVGrad.vertex_grad_reduce);
    pass.setBindGroup(0, this.bgVGrad);
    pass.dispatchWorkgroups(wgV);

    // 3. Fused NN encode (9->96->96 + LayerNorm 1)
    pass.setPipeline(this.pEnc.nn_encode);
    pass.setBindGroup(0, this.bgEnc);
    pass.dispatchWorkgroups(wgNn);

    // 4. Fused NN update (1-ring mean + proj + LN2 + 384 MLP + out_norm + deterministic pool + dir head)
    pass.setPipeline(this.pUpd.nn_update);
    pass.setBindGroup(0, this.bgUpd);
    pass.dispatchWorkgroups(wgNn);

    // 5. Fused NN finish (pool reduce + scale_head + update + history swap)
    pass.setPipeline(this.pFin.nn_finish);
    pass.setBindGroup(0, this.bgFin);
    pass.dispatchWorkgroups(wgV);

    // 6. Optional DAT projection + conditional GPU-resident refresh
    if (this.config.enableDat) {
      this._encodeDatProject(pass, false);
    }
  }

  /**
   * Run one initial self-contact detection pass on current x_ref.
   */
  async forceDetect() {
    this.device.queue.writeBuffer(this.pairCountsBuf, 0, new Uint32Array(8));
    const enc = this.device.createCommandEncoder();
    const pass = enc.beginComputePass();
    this._encodeForceDetect(pass);
    pass.end();
    this.device.queue.submit([enc.finish()]);
    await this.device.queue.onSubmittedWorkDone();
    return this.readDatMeta();
  }

  /**
   * Rung 2 verification: single forward pass of LearnedOptimizer on given inputs.
   */
  async runNetworkOnce(grad3, lastGrad3, lastUpd3, logScale3) {
    const q = this.device.queue;
    const savedDat = this.config.enableDat;
    this.config.enableDat = 0;
    this._writeParams();

    q.writeBuffer(this.gradBuf, 0, packVec3ToVec4(grad3, this.nVerts));
    q.writeBuffer(this.lastGradBuf, 0, packVec3ToVec4(lastGrad3, this.nVerts));
    q.writeBuffer(this.lastUpdBuf, 0, packVec3ToVec4(lastUpd3, this.nVerts));
    q.writeBuffer(this.xCandBuf, 0, new Float32Array(this.nVerts * 4));
    q.writeBuffer(this.statAndLsBuf, this.nStatWg * 16, new Float32Array([logScale3[0], logScale3[1], logScale3[2], 0]));

    const enc = this.device.createCommandEncoder();
    const pass = enc.beginComputePass();
    pass.setPipeline(this.pVGrad.grad_reduce_only);
    pass.setBindGroup(0, this.bgVGrad);
    pass.dispatchWorkgroups(this.nStatWg);

    pass.setPipeline(this.pEnc.nn_encode);
    pass.setBindGroup(0, this.bgEnc);
    pass.dispatchWorkgroups(this.nPoolWg);

    pass.setPipeline(this.pUpd.nn_update);
    pass.setBindGroup(0, this.bgUpd);
    pass.dispatchWorkgroups(this.nPoolWg);

    pass.setPipeline(this.pFin.nn_finish);
    pass.setBindGroup(0, this.bgFin);
    pass.dispatchWorkgroups(this.nStatWg);
    pass.end();

    enc.copyBufferToBuffer(this.lastUpdBuf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    enc.copyBufferToBuffer(this.statAndLsBuf, this.nStatWg * 16, this.readSmallBuf, 0, 16);
    q.submit([enc.finish()]);

    await Promise.all([
      this.readVertsBuf.mapAsync(GPUMapMode.READ),
      this.readSmallBuf.mapAsync(GPUMapMode.READ),
    ]);
    const upd4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    const lsOut = new Float32Array(this.readSmallBuf.getMappedRange(0, 16).slice(0, 16));
    this.readVertsBuf.unmap();
    this.readSmallBuf.unmap();

    this.config.enableDat = savedDat;
    this._writeParams();
    return { update: unpackVec4ToVec3(upd4, this.nVerts), logScale: [lsOut[0], lsOut[1], lsOut[2]] };
  }

  /**
   * Rung 3 verification: compute tet + inertia + gravity gradient on given state.
   */
  async runEnergyGradOnce(xCand3, inertial3, x03 = null) {
    const q = this.device.queue;
    q.writeBuffer(this.xCandBuf, 0, packVec3ToVec4(xCand3, this.nVerts));
    q.writeBuffer(this.inertialBuf, 0, packVec3ToVec4(inertial3, this.nVerts, this.vertexMass));
    if (x03) q.writeBuffer(this.x0Buf, 0, packVec3ToVec4(x03, this.nVerts));

    const enc = this.device.createCommandEncoder();
    const pass = enc.beginComputePass();
    pass.setPipeline(this.pTet.tet_forces);
    pass.setBindGroup(0, this.bgTet);
    pass.dispatchWorkgroups(Math.ceil(this.nTets / 64));

    pass.setPipeline(this.pVGrad.vertex_grad_reduce);
    pass.setBindGroup(0, this.bgVGrad);
    pass.dispatchWorkgroups(this.nStatWg);
    pass.end();

    enc.copyBufferToBuffer(this.gradBuf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    q.submit([enc.finish()]);
    await this.readVertsBuf.mapAsync(GPUMapMode.READ);
    const g4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    this.readVertsBuf.unmap();
    return unpackVec4ToVec3(g4, this.nVerts);
  }

  /**
   * Step `nSubsteps` substeps of `K` iterations each in ONE command buffer!
   * Optionally collects GPU timestamp breakdown of one iteration when `profile: true`.
   */
  async stepSubsteps(nSubsteps = 5, K = 10, { sync = true, profileOneIter = false } = {}) {
    const enc = this.device.createCommandEncoder();
    const wgV = this.nStatWg;

    if (profileOneIter && this.hasTimestamp) {
      // Record individual passes for stage-level GPU hardware timestamp breakdown (1 iter)
      const stages = [];
      const runPass = (label, fn) => {
        const idx = stages.length * 2;
        const p = enc.beginComputePass({
          timestampWrites: { querySet: this.querySet, beginningOfPassWriteIndex: idx, endOfPassWriteIndex: idx + 1 },
        });
        fn(p);
        p.end();
        stages.push(label);
      };
      runPass("tet_forces", (p) => {
        p.setPipeline(this.pTet.tet_forces); p.setBindGroup(0, this.bgTet);
        p.dispatchWorkgroups(Math.ceil(this.nTets / 64));
      });
      if (this.config.enableSelfContact) {
        runPass("self_contact_grad", (p) => {
          p.setPipeline(this.pScGrad.self_contact_vt_grad); p.setBindGroup(0, this.bgScGrad);
          p.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 0);
          p.setPipeline(this.pScGrad.self_contact_ee_grad); p.setBindGroup(0, this.bgScGrad);
          p.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 12);
        });
      }
      runPass("vertex_grad_reduce", (p) => {
        p.setPipeline(this.pVGrad.vertex_grad_reduce); p.setBindGroup(0, this.bgVGrad);
        p.dispatchWorkgroups(wgV);
      });
      runPass("nn_encode", (p) => {
        p.setPipeline(this.pEnc.nn_encode); p.setBindGroup(0, this.bgEnc);
        p.dispatchWorkgroups(this.nPoolWg);
      });
      runPass("nn_update", (p) => {
        p.setPipeline(this.pUpd.nn_update); p.setBindGroup(0, this.bgUpd);
        p.dispatchWorkgroups(this.nPoolWg);
      });
      runPass("nn_finish", (p) => {
        p.setPipeline(this.pFin.nn_finish); p.setBindGroup(0, this.bgFin);
        p.dispatchWorkgroups(wgV);
      });
      if (this.config.enableDat) {
        runPass("dat_project", (p) => { this._encodeDatProject(p, false); });
      }
      enc.resolveQuerySet(this.querySet, 0, stages.length * 2, this.tsResolveBuf, 0);
      enc.copyBufferToBuffer(this.tsResolveBuf, 0, this.tsReadBuf, 0, stages.length * 2 * 8);
      this.device.queue.submit([enc.finish()]);
      await this.tsReadBuf.mapAsync(GPUMapMode.READ);
      const ns = new BigInt64Array(this.tsReadBuf.getMappedRange(0, stages.length * 16).slice(0));
      this.tsReadBuf.unmap();
      const breakdownMs = {};
      let totalMs = 0;
      for (let s = 0; s < stages.length; s++) {
        const ms = Number(ns[s * 2 + 1] - ns[s * 2]) / 1e6;
        breakdownMs[stages[s]] = Math.round(ms * 10000) / 10000;
        totalMs += ms;
      }
      breakdownMs.total_iter_ms = Math.round(totalMs * 10000) / 10000;
      return breakdownMs;
    }

    const passDesc = this.hasTimestamp
      ? { timestampWrites: { querySet: this.querySet, beginningOfPassWriteIndex: 0, endOfPassWriteIndex: 1 } }
      : undefined;
    const pass = enc.beginComputePass(passDesc);
    for (let sub = 0; sub < nSubsteps; sub++) {
      pass.setPipeline(this.pPrepFin.prepare_substep);
      pass.setBindGroup(0, this.bgPrepFin);
      pass.dispatchWorkgroups(wgV);

      if (this.config.enableDat) {
        for (let r = 0; r < this.config.predictorDatRounds; r++) {
          this._encodeDatProject(pass, true);
        }
      }

      for (let it = 0; it < K; it++) {
        this._encodeIteration(pass);
      }

      pass.setPipeline(this.pPrepFin.finish_substep);
      pass.setBindGroup(0, this.bgPrepFin);
      pass.dispatchWorkgroups(wgV);
    }
    pass.end();

    if (this.hasTimestamp) {
      enc.resolveQuerySet(this.querySet, 0, 2, this.tsResolveBuf, 0);
      enc.copyBufferToBuffer(this.tsResolveBuf, 0, this.tsReadBuf, 0, 16);
    }
    this.device.queue.submit([enc.finish()]);

    if (!sync) return null;
    if (this.hasTimestamp) {
      await this.tsReadBuf.mapAsync(GPUMapMode.READ);
      const ns = new BigInt64Array(this.tsReadBuf.getMappedRange(0, 16).slice(0));
      this.tsReadBuf.unmap();
      return { gpuMs: Number(ns[1] - ns[0]) / 1e6 };
    }
    await this.device.queue.onSubmittedWorkDone();
    return { gpuMs: null };
  }

  async readPositionsMorton() {
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(this.x0Buf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    this.device.queue.submit([enc.finish()]);
    await this.readVertsBuf.mapAsync(GPUMapMode.READ);
    const x4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    this.readVertsBuf.unmap();
    return unpackVec4ToVec3(x4, this.nVerts);
  }

  async readPositionsOriginal() {
    const pm = await this.readPositionsMorton();
    const n = this.nVerts;
    const out = new Float32Array(n * 3);
    for (let orig = 0; orig < n; orig++) {
      const m = this.invPerm[orig];
      out[orig * 3] = pm[m * 3];
      out[orig * 3 + 1] = pm[m * 3 + 1];
      out[orig * 3 + 2] = pm[m * 3 + 2];
    }
    return out;
  }

  async readStateMorton() {
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(this.x0Buf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    enc.copyBufferToBuffer(this.statAndLsBuf, this.nStatWg * 16, this.readSmallBuf, 0, 16);
    this.device.queue.submit([enc.finish()]);
    await Promise.all([
      this.readVertsBuf.mapAsync(GPUMapMode.READ),
      this.readSmallBuf.mapAsync(GPUMapMode.READ),
    ]);
    const x4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    const ls = new Float32Array(this.readSmallBuf.getMappedRange(0, 16).slice(0, 16));
    this.readVertsBuf.unmap();
    this.readSmallBuf.unmap();

    const enc2 = this.device.createCommandEncoder();
    enc2.copyBufferToBuffer(this.velBuf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    this.device.queue.submit([enc2.finish()]);
    await this.readVertsBuf.mapAsync(GPUMapMode.READ);
    const v4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    this.readVertsBuf.unmap();

    return {
      positions: unpackVec4ToVec3(x4, this.nVerts),
      velocity: unpackVec4ToVec3(v4, this.nVerts),
      logScale: [ls[0], ls[1], ls[2]],
    };
  }

  async readDatMeta() {
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(this.pairCountsBuf, 0, this.readSmallBuf, 0, 32);
    this.device.queue.submit([enc.finish()]);
    await this.readSmallBuf.mapAsync(GPUMapMode.READ);
    const m = new Uint32Array(this.readSmallBuf.getMappedRange(0, 32).slice(0, 32));
    this.readSmallBuf.unmap();
    return {
      vtCount: m[0],
      eeCount: m[1],
      vtOverflow: m[2],
      eeOverflow: m[3],
      totalRefreshes: m[4],
    };
  }

  destroy() {
    const bufs = [
      this.paramsBuf, this.weightsFp32Buf, this.tetsBuf, this.tetRestBuf,
      this.vTetCsrBuf, this.graphCsrBuf, this.surfTopoBuf, this.x0Buf, this.velBuf,
      this.inertialBuf, this.xCandBuf, this.xRefBuf, this.gradBuf, this.lastGradBuf,
      this.lastUpdBuf, this.dirOrDispBuf, this.tetGradBuf, this.contactGradBuf,
      this.statAndLsBuf, this.h0Buf, this.vBuf, this.poolPartialsBuf,
      this.faceSpheresBuf, this.edgeSpheresBuf, this.pairsBuf, this.fractionsBuf,
      this.pairCountsBuf, this.indirectArgsBuf, this.readVertsBuf, this.readSmallBuf,
    ];
    if (this.weightsMainBuf !== this.weightsFp32Buf) bufs.push(this.weightsMainBuf);
    if (this.hasTimestamp) {
      this.querySet.destroy();
      bufs.push(this.tsResolveBuf, this.tsReadBuf);
    }
    for (const b of bufs) b.destroy();
  }
}
