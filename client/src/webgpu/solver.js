// SPDX-License-Identifier: Apache-2.0
/**
 * WebGpuNedoSolver: Real-time neural soft-body FEM + contact + DAT solver on WebGPU.
 *
 * Runs NeDO's LearnedOptimizer(width=96, depth=1), Stable Neo-Hookean tet elasticity,
 * analytic room/plate contact + friction, one-pass sphere-culled self-contact detection,
 * Galilean co-moving frame (ported from physics/frame.py), safe overflow freeze/grow,
 * deterministic fixed-point self-contact gradients, and Divide-and-Truncate (DAT)
 * projection GPU-resident in a single command buffer.
 */

import { MovingFrame } from "./frame.js";
import {
  SHADER_DAT,
  SHADER_DAT_DISPATCH,
  SHADER_ITER_GATE,
  SHADER_NN_FINISH,
  SHADER_PREPARE_FINISH,
  SHADER_RANGE_MEASURES,
  SHADER_RIGID_PREMOVE,
  SHADER_SELF_CONTACT_DETECT,
  SHADER_SELF_CONTACT_GRAD,
  SHADER_TET_FORCES,
  SHADER_TET_XPBD,
  SHADER_VERTEX_GRAD_REDUCE,
  makeNnEncodeShader,
  makeNnUpdateShader,
} from "./shaders.js";

export const MATERIAL_PRESETS = Object.freeze({
  jelly:  { id: 0, name: "Jelly",  youngModulus: 25000,  poissonRatio: 0.4, density: 1000, friction: 0.52 },
  gummy:  { id: 1, name: "Gummy",  youngModulus: 80000,  poissonRatio: 0.4, density: 1000, friction: 0.60 },
  rubber: { id: 2, name: "Rubber", youngModulus: 200000, poissonRatio: 0.4, density: 1000, friction: 0.72 },
  dough:  { id: 3, name: "Dough",  youngModulus: 400000, poissonRatio: 0.4, density: 1000, friction: 0.80 },
});

export const MATERIAL_PRESETS_BY_ID = Object.freeze([
  MATERIAL_PRESETS.jelly,
  MATERIAL_PRESETS.gummy,
  MATERIAL_PRESETS.rubber,
  MATERIAL_PRESETS.dough,
]);

const PARAMS_STRUCT_BYTES = 256; // 16 vec4s
const PARAMS_SLOT_STRIDE = 256;  // WebGPU minUniformBufferOffsetAlignment
const MAX_BATCH_SUBSTEPS = 16;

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

function unpackVec4ToVec3(src4, n, offset = null) {
  const out = new Float32Array(n * 3);
  const ox = offset ? offset[0] : 0.0;
  const oy = offset ? offset[1] : 0.0;
  const oz = offset ? offset[2] : 0.0;
  for (let i = 0; i < n; i++) {
    out[i * 3] = src4[i * 4] + ox;
    out[i * 3 + 1] = src4[i * 4 + 1] + oy;
    out[i * 3 + 2] = src4[i * 4 + 2] + oz;
  }
  return out;
}

function nextPow2(v) {
  let p = 1;
  while (p < v) p <<= 1;
  return p;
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
    this.nTetWg = Math.ceil(this.nTets / 64);
    this.nFinWg = Math.ceil(this.nVerts / 256);
    this.useSubgroupMatrix = false; // Standard shipping WebGPU FP16 vector FMA
    this.nnBm = opts.nnBm || (this.useF16 ? 32 : 16);
    this.nPoolWg = Math.ceil(this.nVerts / this.nnBm);
    this.maxPairs = opts.maxPairs ?? 262144; // 262k VT + 262k EE pairs default
    this.maxPairCapacity = opts.maxPairCapacity ?? 1048576; // 33.5 MB cap (vec4<u32> resolved pairs)

    // Original-order permutations (solver runs in Morton order)
    this.perm = new Uint32Array(sliceArray(meshBin, meshMeta.arrays.perm));
    this.invPerm = new Uint32Array(sliceArray(meshBin, meshMeta.arrays.inv_perm));
    this.restMorton = new Float32Array(sliceArray(meshBin, meshMeta.arrays.rest));
    this.restVertexMass = new Float32Array(sliceArray(meshBin, meshMeta.arrays.vertex_mass));
    this.massScale = Math.max(0.1, Number(opts.massScale) || 1.0);
    this.vertexMass = new Float32Array(this.nVerts);
    for (let i = 0; i < this.nVerts; i++) this.vertexMass[i] = this.restVertexMass[i] * this.massScale;
    this.partNames = Array.isArray(meshMeta.part_names)
      ? meshMeta.part_names.slice()
      : ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"];
    this.restPartMasses = Array.isArray(meshMeta.part_masses)
      ? Float32Array.from(meshMeta.part_masses)
      : new Float32Array(this.partNames.length);
    this.limbBones = meshMeta.limb_bones || {};
    this.facesMorton = new Uint32Array(sliceArray(meshBin, meshMeta.arrays.faces));
    this.surfVertsMorton = new Uint32Array(sliceArray(meshBin, meshMeta.arrays.surf_verts));
    this._isSurfVert = new Float32Array(this.nVerts);
    for (let i = 0; i < this.surfVertsMorton.length; i++) {
      this._isSurfVert[this.surfVertsMorton[i]] = 1.0;
    }

    // Solver parameters: self-contact + DAT + co-moving frame are ON by default (never ship Tier A!)
    this.config = {
      dt: opts.dt ?? (1.0 / 300.0),
      frameDt: opts.frameDt ?? (1.0 / 60.0),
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
      ceilY: opts.ceilY ?? 1.5,
      roomHx: opts.roomHx ?? 1.2,
      roomHz: opts.roomHz ?? 0.8,
      enableRoom: opts.enableRoom !== false ? 1 : 0,
      enableSelfContact: opts.enableSelfContact !== false ? 1 : 0,
      predictorGravity: opts.predictorGravity !== false ? 1 : 0,
      enableDat: opts.enableDat !== false ? 1 : 0,
      queryRadius: opts.queryRadius ?? 0.02,
      datGamma: opts.datGamma ?? 0.85,
      predictorDatRounds: opts.predictorDatRounds ?? 8,
      comoving: opts.comoving !== false,
      frameSpeedCap: opts.frameSpeedCap,
      enableRigidRef: Boolean(opts.enableRigidRef),
      enableXpbdUninvert: Boolean(opts.enableXpbdUninvert),
      frameVelocityMode: opts.frameVelocityMode || "midrange",
      autoGrowPairs: opts.autoGrowPairs !== false,
      gpuWorkMultiplier: Math.max(1.0, Number(opts.gpuWorkMultiplier) || 1.0),
      maxSubstepsPerSubmit: Math.max(0, Math.trunc(opts.maxSubstepsPerSubmit ?? 0)),
      minIters: Math.max(0, Math.trunc(opts.minIters ?? 0)),
      adaptScaleTol: Math.max(0.0, Number(opts.adaptScaleTol) || 0.0),
      adaptGradTol: Math.max(0.0, Number(opts.adaptGradTol) || 0.0),
      grabTarget: [0, 0, 0, 0],
      grabAnchor: [0, 0, 0, 0],
      plate: [0, 2.0, 0.0, 0.0],
      pusher: opts.pusher ? opts.pusher.slice(0, 4) : [0, 0, 0, 0],
      barrier: opts.barrier ? opts.barrier.slice(0, 4) : [0, 0, 0, 0],
    };

    this.frame = MovingFrame.forConfig(this.config, this.config.frameDt);
    this.stepIndex = 0;
    this._cachedVelStats = { mean: [0, 0, 0], midrange: [0, 0, 0], vmin: [0, 0, 0], vmax: [0, 0, 0] };
    this._cachedPosAabb = { min: [-0.2, 0.0, -0.2], max: [0.2, 0.5, 0.2] };
    this._overflowed = false;
    this._hasPinned = false;
    this.overflowEvents = 0;
    this.bufferGrowCount = 0;
    this._zeroU32 = new Uint32Array(1);
    this._zeroU32x4 = new Uint32Array(4);

    this._createBuffers(meshBin, weightsFp32Bin, opts.weightsFp16Bin || null);
    this._createPipelines();
    this._createBindGroups();
    this._writeParamsSlot(0, this.frame.offset, [0, 0, 0], [0, 0, 0]);
    this.device.queue.writeBuffer(this.paramsBuf, 0, this._paramsBatchRaw, 0, PARAMS_SLOT_STRIDE);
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

    // Dynamic uniform buffer: MAX_BATCH_SUBSTEPS slots of 256 bytes each
    this.paramsBuf = this._makeBuffer(PARAMS_SLOT_STRIDE * MAX_BATCH_SUBSTEPS, GPUBufferUsage.UNIFORM | DST);
    this._paramsBatchRaw = new ArrayBuffer(PARAMS_SLOT_STRIDE * MAX_BATCH_SUBSTEPS);
    this._paramsBatchU32 = new Uint32Array(this._paramsBatchRaw);
    this._paramsBatchF32 = new Float32Array(this._paramsBatchRaw);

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
    const tetPart = a.tet_part ? sliceArray(meshBin, a.tet_part) : new Uint32Array(this.nTets);
    this.tetPartBuf = this._makeBuffer(tetPart.byteLength, S, tetPart);
    this.rangePartialsBuf = this._makeBuffer((4 + this.nTetWg * 2 + this.nStatWg * 2) * 16, S | SRC);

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
    const refInit4 = packVec3ToVec4(this.restMorton, this.nVerts, this._isSurfVert);
    const inertialInit = packVec3ToVec4(this.restMorton, this.nVerts, this.vertexMass);
    this.x0Buf = this._makeBuffer(v4Bytes, S | SRC | DST, rest4);
    this.velBuf = this._makeBuffer(v4Bytes, S | SRC | DST);
    this.inertialBuf = this._makeBuffer(v4Bytes, S | SRC | DST, inertialInit);
    this.xCandBuf = this._makeBuffer(v4Bytes, S | SRC | DST, rest4);
    this.xRefBuf = this._makeBuffer(v4Bytes, S | SRC | DST, refInit4);
    this.gradBuf = this._makeBuffer(v4Bytes, S | SRC | DST);
    this.lastGradBuf = this._makeBuffer(v4Bytes, S | SRC | DST);
    this.lastUpdBuf = this._makeBuffer(v4Bytes, S | SRC | DST);
    this.dirOrDispBuf = this._makeBuffer(v4Bytes, S | SRC | DST);

    // Per-workgroup velocity & AABB stats for zero-roundtrip co-moving frame selection (nStatWg * 5 vec4s)
    this.velStatsBytes = this.nStatWg * 5 * 16;
    this.velStatsBuf = this._makeBuffer(this.velStatsBytes, S | SRC | DST);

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
    // Append per-tile conservative AABBs (2 vec4s per 32-item tile) to faceSpheresBuf / edgeSpheresBuf
    const nFaceTiles = Math.ceil(this.nFaces / 32);
    const nEdgeTiles = Math.ceil(this.nSurfEdges / 32);
    this.faceSpheresBuf = this._makeBuffer((this.nFaces + nFaceTiles * 2) * 16, S);
    this.edgeSpheresBuf = this._makeBuffer((this.nSurfEdges + nEdgeTiles * 2) * 16, S);
    this.pairsBuf = this._makeBuffer(this.maxPairs * 2 * 16, S | SRC);
    this.fractionsBuf = this._makeBuffer((this.nVerts + 4) * 4, S | SRC | DST);
    this.datStepBuf = this._makeBuffer(v4Bytes, S);
    this.pairCountsBuf = this._makeBuffer(8 * 4, S | SRC | DST);
    this.indirectArgsBuf = this._makeBuffer(27 * 4, S | IND | SRC | DST);
    this.iterIndirectBuf = this._makeBuffer(24 * 4, S | IND | DST);
    this.rigidPartialsBuf = this._makeBuffer(this.nStatWg * 5 * 16, S);

    // Staging readback buffers
    this.readVertsBuf = this._makeBuffer(v4Bytes, GPUBufferUsage.MAP_READ | DST);
    // readSmallBuf holds [0..31]=pair_counts (32 B), [32..32+velStatsBytes]=vel_stats, [+0..63]=range_metrics
    this.readSmallBuf = this._makeBuffer(Math.max(1024, 128 + this.velStatsBytes), GPUBufferUsage.MAP_READ | DST);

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
        buffer: t === "uniform"
          ? { type: "uniform", hasDynamicOffset: true, minBindingSize: PARAMS_STRUCT_BYTES }
          : { type: t },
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

    this.pPrepFin = makePipelines(SHADER_PREPARE_FINISH, [U, RW, RW, RW, RW, RW, RW, RW], ["prepare_substep", "finish_substep"]);
    this.pTet = makePipelines(SHADER_TET_FORCES, [U, R, R, R, RW], ["tet_forces"]);
    this.pVGrad = makePipelines(SHADER_VERTEX_GRAD_REDUCE, [U, R, R, R, R, R, RW, RW, RW], ["vertex_grad_reduce", "grad_reduce_only"]);
    this.pEnc = makePipelines(makeNnEncodeShader(this.useF16, this.useSubgroupMatrix, this.nnBm), [U, R, R, R, R, R, RW, RW], ["nn_encode"]);
    this.pUpd = makePipelines(makeNnUpdateShader(this.useF16, this.useSubgroupMatrix, this.nnBm), [U, R, R, R, R, RW, RW], ["nn_update"]);
    this.pFin = makePipelines(SHADER_NN_FINISH, [U, R, RW, R, RW, R, RW, RW, RW], ["nn_scale_head", "nn_finish"]);
    this.pDetect = makePipelines(SHADER_SELF_CONTACT_DETECT, [U, R, R, RW, RW, RW, RW], [
      "build_surf_spheres", "detect_vt_onepass", "detect_ee_onepass",
    ]);
    this.pScGrad = makePipelines(SHADER_SELF_CONTACT_GRAD, [U, R, R, R, R, RW], [
      "self_contact_vt_grad", "self_contact_ee_grad",
    ]);
    this.pDat = makePipelines(SHADER_DAT, [U, RW, RW, R, RW, R, RW, R, R], [
      "dat_init", "dat_vt_truncate", "dat_ee_truncate", "dat_tet_truncate",
      "dat_apply_iter", "dat_apply_predictor",
    ]);
    this.pTetXpbd = makePipelines(SHADER_TET_XPBD, [U, RW, RW, R, R, RW, RW, RW, RW], [
      "tet_xpbd_init", "tet_xpbd_init_next", "tet_xpbd_accum", "tet_xpbd_step", "tet_xpbd_finalize", "tet_xpbd_sync_x0",
    ]);
    this.pDatDisp = makePipelines(SHADER_DAT_DISPATCH, [U, R, RW, RW, RW, RW], [
      "dat_prepare_refresh", "dat_update_pair_indirect",
    ]);
    this.pIterGate = makePipelines(SHADER_ITER_GATE, [U, R, R, RW, R], [
      "iter_gate_reset", "iter_gate_check", "iter_gate_xpbd",
    ]);
    this.pRigid = makePipelines(SHADER_RIGID_PREMOVE, [U, RW, RW, RW, R, RW], [
      "rigid_centroids", "rigid_cov", "rigid_solve", "rigid_plane_check", "rigid_apply",
    ]);
    this.pRange = makePipelines(SHADER_RANGE_MEASURES, [U, R, R, R, R, RW], [
      "range_part_energy", "range_contact_forces", "range_reduce",
    ]);
  }

  _mkBg(bgl, bufs) {
    return this.device.createBindGroup({
      layout: bgl,
      entries: bufs.map((buffer, i) => ({
        binding: i,
        resource: i === 0 ? { buffer, offset: 0, size: PARAMS_STRUCT_BYTES } : { buffer },
      })),
    });
  }

  _createBindGroups() {
    this.bgPrepFin = this._mkBg(this.pPrepFin.bgl, [
      this.paramsBuf, this.x0Buf, this.velBuf, this.inertialBuf,
      this.xCandBuf, this.dirOrDispBuf, this.velStatsBuf, this.pairCountsBuf,
    ]);
    this.bgTet = this._mkBg(this.pTet.bgl, [
      this.paramsBuf, this.xCandBuf, this.tetsBuf, this.tetRestBuf, this.tetGradBuf,
    ]);
    this.bgVGrad = this._mkBg(this.pVGrad.bgl, [
      this.paramsBuf, this.xCandBuf, this.x0Buf, this.inertialBuf, this.vTetCsrBuf,
      this.tetGradBuf, this.contactGradBuf, this.gradBuf, this.statAndLsBuf,
    ]);
    this.bgEnc = this._mkBg(this.pEnc.bgl, [
      this.paramsBuf, this.gradBuf, this.lastGradBuf, this.lastUpdBuf,
      this.statAndLsBuf, this.weightsMainBuf, this.h0Buf, this.vBuf,
    ]);
    this.bgUpd = this._mkBg(this.pUpd.bgl, [
      this.paramsBuf, this.vBuf, this.graphCsrBuf, this.h0Buf,
      this.weightsMainBuf, this.poolPartialsBuf, this.dirOrDispBuf,
    ]);
    this.bgFin = this._mkBg(this.pFin.bgl, [
      this.paramsBuf, this.poolPartialsBuf, this.dirOrDispBuf, this.weightsFp32Buf,
      this.statAndLsBuf, this.gradBuf, this.lastGradBuf, this.lastUpdBuf, this.xCandBuf,
    ]);
    this._createPairBindGroups();
    this.bgDatDisp = this._mkBg(this.pDatDisp.bgl, [
      this.paramsBuf, this.xCandBuf, this.xRefBuf, this.fractionsBuf,
      this.pairCountsBuf, this.indirectArgsBuf,
    ]);
    this.bgTetXpbd = this._mkBg(this.pTetXpbd.bgl, [
      this.paramsBuf, this.xCandBuf, this.datStepBuf, this.tetsBuf,
      this.tetRestBuf, this.contactGradBuf, this.fractionsBuf, this.dirOrDispBuf, this.x0Buf,
    ]);
    this.bgIterGate = this._mkBg(this.pIterGate.bgl, [
      this.paramsBuf, this.statAndLsBuf, this.pairCountsBuf, this.iterIndirectBuf, this.fractionsBuf,
    ]);
    this.bgRigid = this._mkBg(this.pRigid.bgl, [
      this.paramsBuf, this.xCandBuf, this.dirOrDispBuf, this.xRefBuf,
      this.pairCountsBuf, this.rigidPartialsBuf,
    ]);
    this.bgRange = this._mkBg(this.pRange.bgl, [
      this.paramsBuf, this.x0Buf, this.tetsBuf, this.tetRestBuf,
      this.tetPartBuf, this.rangePartialsBuf,
    ]);
  }

  _createPairBindGroups() {
    this.bgDetect = this._mkBg(this.pDetect.bgl, [
      this.paramsBuf, this.xRefBuf, this.surfTopoBuf, this.faceSpheresBuf,
      this.edgeSpheresBuf, this.pairsBuf, this.pairCountsBuf,
    ]);
    this.bgScGrad = this._mkBg(this.pScGrad.bgl, [
      this.paramsBuf, this.xCandBuf, this.x0Buf,
      this.pairsBuf, this.pairCountsBuf, this.contactGradBuf,
    ]);
    this.bgDat = this._mkBg(this.pDat.bgl, [
      this.paramsBuf, this.xCandBuf, this.dirOrDispBuf, this.xRefBuf,
      this.lastUpdBuf, this.pairsBuf, this.fractionsBuf, this.pairCountsBuf, this.tetsBuf,
    ]);
  }

  _writeParamsSlot(slotIndex, frameOffsetNext, frameStep, velShift, pusherOverride = null, barrierOverride = null) {
    const c = this.config;
    const base = slotIndex * (PARAMS_SLOT_STRIDE / 4);
    const u = this._paramsBatchU32;
    const f = this._paramsBatchF32;
    const damping = c.dampingRate > 0 ? Math.exp(-c.dampingRate * c.dt) : 1.0;
    const datRadius = c.datGamma * c.queryRadius * 0.5;
    const pusher = pusherOverride || c.pusher;
    const barrier = barrierOverride || c.barrier;

    u[base + 0] = this.nVerts;
    u[base + 1] = this.nTets;
    u[base + 2] = this.nStatWg;
    u[base + 3] = this.nPoolWg;

    f[base + 4] = c.dt;
    f[base + 5] = c.gravity;
    f[base + 6] = c.mu;
    f[base + 7] = c.lam;

    f[base + 8] = damping;
    f[base + 9] = c.minLogScale;
    f[base + 10] = c.bodyRadius;
    f[base + 11] = c.bodyK;

    f[base + 12] = c.friction;
    f[base + 13] = c.frictionEps * c.dt;
    f[base + 14] = c.selfRadius;
    f[base + 15] = c.selfK;

    f[base + 16] = c.floorY;
    f[base + 17] = c.ceilY;
    f[base + 18] = c.roomHx;
    f[base + 19] = c.roomHz;

    u[base + 20] = c.enableRoom ? 1 : 0;
    u[base + 21] = c.enableSelfContact ? 1 : 0;
    u[base + 22] = c.predictorGravity ? 1 : 0;
    u[base + 23] = c.enableDat ? 1 : 0;

    f[base + 24] = c.queryRadius;
    f[base + 25] = c.datGamma;
    f[base + 26] = datRadius;
    f[base + 27] = datRadius * (1.0 - 1.0e-6);

    u[base + 28] = this.nFaces;
    u[base + 29] = this.nSurfEdges;
    u[base + 30] = this.nSurfVerts;
    u[base + 31] = this.maxPairs;

    f[base + 32] = c.grabTarget[0]; f[base + 33] = c.grabTarget[1]; f[base + 34] = c.grabTarget[2]; f[base + 35] = c.grabTarget[3];
    f[base + 36] = c.grabAnchor[0]; f[base + 37] = c.grabAnchor[1]; f[base + 38] = c.grabAnchor[2]; f[base + 39] = c.grabAnchor[3];
    f[base + 40] = c.plate[0];      f[base + 41] = c.plate[1];      f[base + 42] = c.plate[2];      f[base + 43] = c.plate[3];

    f[base + 44] = frameOffsetNext[0]; f[base + 45] = frameOffsetNext[1]; f[base + 46] = frameOffsetNext[2]; f[base + 47] = c.adaptScaleTol;
    f[base + 48] = frameStep[0];       f[base + 49] = frameStep[1];       f[base + 50] = frameStep[2];       f[base + 51] = c.adaptGradTol;
    f[base + 52] = velShift[0];        f[base + 53] = velShift[1];        f[base + 54] = velShift[2];        f[base + 55] = 0.0;
    f[base + 56] = pusher[0];          f[base + 57] = pusher[1];          f[base + 58] = pusher[2];          f[base + 59] = pusher[3];
    f[base + 60] = barrier[0];         f[base + 61] = barrier[1];         f[base + 62] = barrier[2];         f[base + 63] = barrier[3];
  }

  _writeParams() {
    this._writeParamsSlot(0, this.frame.offset, [0, 0, 0], [0, 0, 0]);
    this.device.queue.writeBuffer(this.paramsBuf, 0, this._paramsBatchRaw, 0, PARAMS_SLOT_STRIDE);
  }

  setConfig(changes) {
    Object.assign(this.config, changes);
    if (changes.gpuWorkMultiplier !== undefined) {
      this.config.gpuWorkMultiplier = Math.max(1.0, Number(changes.gpuWorkMultiplier) || 1.0);
    }
    if (changes.maxSubstepsPerSubmit !== undefined) {
      this.config.maxSubstepsPerSubmit = Math.max(0, Math.trunc(changes.maxSubstepsPerSubmit) || 0);
    }
    // Rebuild MovingFrame rules (preserve current offset/velocity)
    const saved = this.frame.cloneState();
    this.frame = MovingFrame.forConfig(this.config, this.config.frameDt);
    this.frame.restoreState(saved);
    this._writeParams();
  }

  setMassScale(scale = 1.0) {
    this.massScale = Math.max(0.1, Number(scale) || 1.0);
    for (let i = 0; i < this.nVerts; i++) this.vertexMass[i] = this.restVertexMass[i] * this.massScale;
  }

  setMaterial(presetNameOrIdOrObj) {
    let p;
    if (typeof presetNameOrIdOrObj === "number") {
      p = MATERIAL_PRESETS_BY_ID[presetNameOrIdOrObj];
    } else if (typeof presetNameOrIdOrObj === "string") {
      p = MATERIAL_PRESETS[presetNameOrIdOrObj.toLowerCase()];
    } else {
      p = presetNameOrIdOrObj;
    }
    if (!p) throw new Error(`Unknown material preset: ${presetNameOrIdOrObj}`);
    const { mu, lam } = lameFromPreset(p.youngModulus, p.poissonRatio ?? 0.4, true);
    this.config.mu = mu;
    this.config.lam = lam;
    if (p.friction !== undefined) this.config.friction = p.friction;
    this._writeParams();
  }

  _computeVelStatsCpu(vel3, pos3 = null) {
    let mvx = 0, mvy = 0, mvz = 0, mSum = 0;
    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    let pMinX = Infinity, pMinY = Infinity, pMinZ = Infinity;
    let pMaxX = -Infinity, pMaxY = -Infinity, pMaxZ = -Infinity;
    for (let i = 0; i < this.nVerts; i++) {
      const m = this.vertexMass[i];
      const vx = vel3[i * 3], vy = vel3[i * 3 + 1], vz = vel3[i * 3 + 2];
      mvx += m * vx; mvy += m * vy; mvz += m * vz; mSum += m;
      if (vx < minX) minX = vx; if (vx > maxX) maxX = vx;
      if (vy < minY) minY = vy; if (vy > maxY) maxY = vy;
      if (vz < minZ) minZ = vz; if (vz > maxZ) maxZ = vz;
      if (pos3) {
        const px = pos3[i * 3], py = pos3[i * 3 + 1], pz = pos3[i * 3 + 2];
        if (px < pMinX) pMinX = px; if (px > pMaxX) pMaxX = px;
        if (py < pMinY) pMinY = py; if (py > pMaxY) pMaxY = py;
        if (pz < pMinZ) pMinZ = pz; if (pz > pMaxZ) pMaxZ = pz;
      }
    }
    const invM = mSum > 0 ? 1.0 / mSum : 0.0;
    this._cachedVelStats = {
      mean: [mvx * invM, mvy * invM, mvz * invM],
      midrange: [0.5 * (minX + maxX), 0.5 * (minY + maxY), 0.5 * (minZ + maxZ)],
      vmin: [minX, minY, minZ],
      vmax: [maxX, maxY, maxZ],
    };
    if (pos3) {
      this._cachedPosAabb = {
        min: [pMinX, pMinY, pMinZ],
        max: [pMaxX, pMaxY, pMaxZ],
      };
    }
  }

  _updateVelStatsFromGpu(f32View) {
    let mvx = 0, mvy = 0, mvz = 0, mSum = 0;
    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    let pMinX = Infinity, pMinY = Infinity, pMinZ = Infinity;
    let pMaxX = -Infinity, pMaxY = -Infinity, pMaxZ = -Infinity;
    for (let w = 0; w < this.nStatWg; w++) {
      const b = w * 20;
      mvx += f32View[b]; mvy += f32View[b + 1]; mvz += f32View[b + 2]; mSum += f32View[b + 3];
      const lnx = f32View[b + 4], lny = f32View[b + 5], lnz = f32View[b + 6];
      const lxx = f32View[b + 8], lxy = f32View[b + 9], lxz = f32View[b + 10];
      const xnx = f32View[b + 12], xny = f32View[b + 13], xnz = f32View[b + 14];
      const xxx = f32View[b + 16], xxy = f32View[b + 17], xxz = f32View[b + 18];
      if (lnx < minX) minX = lnx; if (lny < minY) minY = lny; if (lnz < minZ) minZ = lnz;
      if (lxx > maxX) maxX = lxx; if (lxy > maxY) maxY = lxy; if (lxz > maxZ) maxZ = lxz;
      if (xnx < pMinX) pMinX = xnx; if (xny < pMinY) pMinY = xny; if (xnz < pMinZ) pMinZ = xnz;
      if (xxx > pMaxX) pMaxX = xxx; if (xxy > pMaxY) pMaxY = xxy; if (xxz > pMaxZ) pMaxZ = xxz;
    }
    const invM = mSum > 0 ? 1.0 / mSum : 0.0;
    this._cachedVelStats = {
      mean: [mvx * invM, mvy * invM, mvz * invM],
      midrange: [0.5 * (minX + maxX), 0.5 * (minY + maxY), 0.5 * (minZ + maxZ)],
      vmin: [minX, minY, minZ],
      vmax: [maxX, maxY, maxZ],
    };
    this._cachedPosAabb = {
      min: [pMinX, pMinY, pMinZ],
      max: [pMaxX, pMaxY, pMaxZ],
    };
  }

  /**
   * Set positions and velocities (in solver Morton order, world coordinates) and reset history & frame.
   */
  setStateMorton(pos3, vel3, { pinned = null, logScale = null } = {}) {
    const q = this.device.queue;
    this.frame.reset();
    this.stepIndex = 0;
    this._overflowed = false;
    this._computeVelStatsCpu(vel3, pos3);

    let pinW = null;
    this._hasPinned = false;
    if (pinned) {
      pinW = new Float32Array(this.nVerts);
      for (let i = 0; i < this.nVerts; i++) {
        if (pinned[i]) {
          pinW[i] = -1.0;
          this._hasPinned = true;
        } else {
          pinW[i] = 0.0;
        }
      }
    }
    const x4 = packVec3ToVec4(pos3, this.nVerts, pinW);
    const ref4 = packVec3ToVec4(pos3, this.nVerts, this._isSurfVert);
    const v4 = packVec3ToVec4(vel3, this.nVerts, null);
    const in4 = packVec3ToVec4(pos3, this.nVerts, this.vertexMass);
    const zeros = new Float32Array(this.nVerts * 4);
    q.writeBuffer(this.x0Buf, 0, x4);
    q.writeBuffer(this.xCandBuf, 0, x4);
    q.writeBuffer(this.xRefBuf, 0, ref4);
    q.writeBuffer(this.velBuf, 0, v4);
    q.writeBuffer(this.inertialBuf, 0, in4);
    q.writeBuffer(this.lastGradBuf, 0, zeros);
    q.writeBuffer(this.lastUpdBuf, 0, zeros);
    q.writeBuffer(this.contactGradBuf, 0, new Uint32Array(this.nVerts * 3));
    const lsVal = logScale ?? [this.config.initialLogScale, this.config.initialLogScale, this.config.initialLogScale];
    q.writeBuffer(this.statAndLsBuf, this.nStatWg * 16, new Float32Array([lsVal[0], lsVal[1], lsVal[2], 0]));
    q.writeBuffer(this.pairCountsBuf, 0, new Uint32Array(8));
    q.writeBuffer(this.indirectArgsBuf, 0, new Uint32Array(27));
    q.writeBuffer(this.iterIndirectBuf, 0, new Uint32Array(24));
    this._writeParams();
  }

  /**
   * Set positions and velocities in original mesh vertex order (applies Morton permutation).
   */
  setStateOriginal(posOrig3, velOrig3, opts = {}) {
    const n = this.nVerts;
    const pm = new Float32Array(n * 3);
    const vm = new Float32Array(n * 3);
    let pinM = null;
    if (opts.pinned) pinM = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const src = this.perm[i];
      pm[i * 3] = posOrig3[src * 3];
      pm[i * 3 + 1] = posOrig3[src * 3 + 1];
      pm[i * 3 + 2] = posOrig3[src * 3 + 2];
      vm[i * 3] = velOrig3[src * 3];
      vm[i * 3 + 1] = velOrig3[src * 3 + 1];
      vm[i * 3 + 2] = velOrig3[src * 3 + 2];
      if (pinM) pinM[i] = opts.pinned[src] ? -1.0 : 0.0;
    }
    this.setStateMorton(pm, vm, { ...opts, pinned: pinM });
  }

  /**
   * Apply a localized or global velocity impulse in world coordinates (capped at speedCap).
   * Used by interactive poke and throw release on the GPU.
   */
  async applyVelocityImpulseMorton(dv3, speedCap = 10.0) {
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(this.velBuf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    this.device.queue.submit([enc.finish()]);
    await this.readVertsBuf.mapAsync(GPUMapMode.READ);
    const v4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    this.readVertsBuf.unmap();

    const fvx = this.frame.velocity[0], fvy = this.frame.velocity[1], fvz = this.frame.velocity[2];
    const cap2 = speedCap * speedCap;
    const vSolver3 = new Float32Array(this.nVerts * 3);
    for (let i = 0; i < this.nVerts; i++) {
      let wx = v4[i * 4] + fvx + dv3[i * 3];
      let wy = v4[i * 4 + 1] + fvy + dv3[i * 3 + 1];
      let wz = v4[i * 4 + 2] + fvz + dv3[i * 3 + 2];
      const s2 = wx * wx + wy * wy + wz * wz;
      if (s2 > cap2) {
        const s = speedCap / Math.sqrt(s2);
        wx *= s; wy *= s; wz *= s;
      }
      const sx = wx - fvx, sy = wy - fvy, sz = wz - fvz;
      v4[i * 4] = sx; v4[i * 4 + 1] = sy; v4[i * 4 + 2] = sz;
      vSolver3[i * 3] = sx; vSolver3[i * 3 + 1] = sy; vSolver3[i * 3 + 2] = sz;
    }
    this.device.queue.writeBuffer(this.velBuf, 0, v4);
    this._computeVelStatsCpu(vSolver3);
  }

  /**
   * Update pinned vertex flags (in Morton order) without disturbing positions or velocities.
   * pinnedMorton[i] truthy => pinned (-1.0), falsy => free (0.0).
   */
  async updatePinnedMorton(pinnedMorton) {
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(this.x0Buf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    this.device.queue.submit([enc.finish()]);
    await this.readVertsBuf.mapAsync(GPUMapMode.READ);
    const x4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    this.readVertsBuf.unmap();
    this._hasPinned = false;
    for (let i = 0; i < this.nVerts; i++) {
      if (pinnedMorton[i]) {
        x4[i * 4 + 3] = -1.0;
        this._hasPinned = true;
      } else {
        x4[i * 4 + 3] = 0.0;
      }
    }
    this.device.queue.writeBuffer(this.x0Buf, 0, x4);
  }

  /**
   * Grow the self-contact pair buffer safely when overflow is detected.
   * Returns true if buffer grew, false if already at maxPairCapacity.
   */
  _growPairBuffer(neededPairs) {
    if (this.maxPairs >= this.maxPairCapacity) return false;
    const target = Math.min(
      this.maxPairCapacity,
      nextPow2(Math.max(Math.ceil(neededPairs * 1.5), this.maxPairs * 2))
    );
    if (target <= this.maxPairs) return false;
    this.pairsBuf.destroy();
    this.maxPairs = target;
    this.pairsBuf = this._makeBuffer(this.maxPairs * 2 * 16, GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC);
    this._createPairBindGroups();
    this._writeParams();
    this.bufferGrowCount += 1;
    return true;
  }

  // ---- Low-level pass encoders ----

  _encodeForceDetect(pass, dynOff = 0) {
    const d = [dynOff];
    pass.setPipeline(this.pDetect.build_surf_spheres);
    pass.setBindGroup(0, this.bgDetect, d);
    pass.dispatchWorkgroups(Math.ceil(Math.max(this.nFaces, this.nSurfEdges) / 32));

    pass.setPipeline(this.pDetect.detect_vt_onepass);
    pass.setBindGroup(0, this.bgDetect, d);
    pass.dispatchWorkgroups(Math.ceil(this.nSurfVerts / 32));

    pass.setPipeline(this.pDetect.detect_ee_onepass);
    pass.setBindGroup(0, this.bgDetect, d);
    pass.dispatchWorkgroups(Math.ceil(this.nSurfEdges / 32));

    pass.setPipeline(this.pDatDisp.dat_update_pair_indirect);
    pass.setBindGroup(0, this.bgDatDisp, d);
    pass.dispatchWorkgroups(1);
  }

  _encodeDatProject(pass, isPredictor, dynOff, conditionalPred = false, gatedIter = false) {
    const d = [dynOff];
    const wgV = this.nStatWg;
    const indBuf = gatedIter ? this.iterIndirectBuf : this.indirectArgsBuf;
    const vtOff = conditionalPred ? 60 : (gatedIter ? 48 : 0);
    const eeOff = conditionalPred ? 72 : (gatedIter ? 60 : 12);

    pass.setPipeline(this.pDat.dat_init);
    pass.setBindGroup(0, this.bgDat, d);
    if (conditionalPred) pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 84);
    else if (gatedIter) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);
    else pass.dispatchWorkgroups(wgV);

    pass.setPipeline(this.pDat.dat_vt_truncate);
    pass.setBindGroup(0, this.bgDat, d);
    pass.dispatchWorkgroupsIndirect(indBuf, vtOff);

    pass.setPipeline(this.pDat.dat_ee_truncate);
    pass.setBindGroup(0, this.bgDat, d);
    pass.dispatchWorkgroupsIndirect(indBuf, eeOff);

    pass.setPipeline(this.pDat.dat_tet_truncate);
    pass.setBindGroup(0, this.bgDat, d);
    if (conditionalPred) pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 96);
    else if (gatedIter) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 72);
    else pass.dispatchWorkgroups(Math.ceil(this.nTets / 256));

    pass.setPipeline(isPredictor ? this.pDat.dat_apply_predictor : this.pDat.dat_apply_iter);
    pass.setBindGroup(0, this.bgDat, d);
    if (conditionalPred) pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 84);
    else if (gatedIter) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);
    else pass.dispatchWorkgroups(wgV);

    pass.setPipeline(this.pDatDisp.dat_prepare_refresh);
    pass.setBindGroup(0, this.bgDatDisp, d);
    if (gatedIter) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);
    else pass.dispatchWorkgroups(wgV);

    // Conditional GPU-resident re-detection (0 workgroups when refresh == 0 or overflowed!)
    pass.setPipeline(this.pDetect.build_surf_spheres);
    pass.setBindGroup(0, this.bgDetect, d);
    pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 48);

    pass.setPipeline(this.pDetect.detect_vt_onepass);
    pass.setBindGroup(0, this.bgDetect, d);
    pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 24);

    pass.setPipeline(this.pDetect.detect_ee_onepass);
    pass.setBindGroup(0, this.bgDetect, d);
    pass.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 36);

    pass.setPipeline(this.pDatDisp.dat_update_pair_indirect);
    pass.setBindGroup(0, this.bgDatDisp, d);
    pass.dispatchWorkgroups(1);
  }

  _encodeIteration(pass, dynOff, iterIdx = 0, gated = false) {
    const d = [dynOff];
    const wgTet = Math.ceil(this.nTets / 64);
    const wgV = this.nStatWg;
    const wgNn = this.nPoolWg;

    pass.setPipeline(this.pTet.tet_forces);
    pass.setBindGroup(0, this.bgTet, d);
    if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 0);
    else pass.dispatchWorkgroups(wgTet);

    if (this.config.enableSelfContact) {
      pass.setPipeline(this.pScGrad.self_contact_vt_grad);
      pass.setBindGroup(0, this.bgScGrad, d);
      pass.dispatchWorkgroupsIndirect(gated ? this.iterIndirectBuf : this.indirectArgsBuf, gated ? 48 : 0);

      pass.setPipeline(this.pScGrad.self_contact_ee_grad);
      pass.setBindGroup(0, this.bgScGrad, d);
      pass.dispatchWorkgroupsIndirect(gated ? this.iterIndirectBuf : this.indirectArgsBuf, gated ? 60 : 12);
    }

    pass.setPipeline(this.pVGrad.vertex_grad_reduce);
    pass.setBindGroup(0, this.bgVGrad, d);
    if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);
    else pass.dispatchWorkgroups(wgV);

    pass.setPipeline(this.pEnc.nn_encode);
    pass.setBindGroup(0, this.bgEnc, d);
    if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 24);
    else pass.dispatchWorkgroups(wgNn);

    pass.setPipeline(this.pUpd.nn_update);
    pass.setBindGroup(0, this.bgUpd, d);
    if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 24);
    else pass.dispatchWorkgroups(wgNn);

    // Honest slow-GPU test switch (default 1.0 = zero extra dispatches):
    // Re-runs pure idempotent NN/tet compute passes (zero physics side effects)
    // so total GPU work scales by >= gpuWorkMultiplier in hardware timestamps & wall time.
    const mult = this.config.gpuWorkMultiplier;
    if (mult > 1.001) {
      const targetExtra = (mult - 1.0) * 1.12;
      const nPair = Math.floor(targetExtra / 0.77);
      for (let r = 0; r < nPair; r++) {
        pass.setPipeline(this.pTet.tet_forces);
        pass.setBindGroup(0, this.bgTet, d);
        if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 0);
        else pass.dispatchWorkgroups(wgTet);
        pass.setPipeline(this.pEnc.nn_encode);
        pass.setBindGroup(0, this.bgEnc, d);
        if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 24);
        else pass.dispatchWorkgroups(wgNn);
        pass.setPipeline(this.pUpd.nn_update);
        pass.setBindGroup(0, this.bgUpd, d);
        if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 24);
        else pass.dispatchWorkgroups(wgNn);
      }
      const remUpd = Math.max(0.0, (targetExtra - nPair * 0.77) / 0.66);
      const nUpd = Math.floor(remUpd) + ((((iterIdx * 7) % 10) / 10.0) < (remUpd - Math.floor(remUpd)) ? 1 : 0);
      for (let r = 0; r < nUpd; r++) {
        pass.setPipeline(this.pUpd.nn_update);
        pass.setBindGroup(0, this.bgUpd, d);
        if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 24);
        else pass.dispatchWorkgroups(wgNn);
      }
    }

    pass.setPipeline(this.pFin.nn_scale_head);
    pass.setBindGroup(0, this.bgFin, d);
    if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 84);
    else pass.dispatchWorkgroups(1);

    pass.setPipeline(this.pFin.nn_finish);
    pass.setBindGroup(0, this.bgFin, d);
    if (gated) pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 36);
    else pass.dispatchWorkgroups(this.nFinWg);

    if (this.config.enableDat) {
      this._encodeDatProject(pass, false, dynOff, false, gated);
    }
  }

  /**
   * Run one initial self-contact detection pass on current x_ref (with safe overflow grow+retry).
   * If `syncRefFromX0` is true, copies x0Buf -> xRefBuf first.
   */
  async forceDetect({ syncRefFromX0 = false } = {}) {
    for (let attempt = 0; attempt < 6; attempt++) {
      this._writeParams();
      // Reset [0..3] (vt, ee, vtOvf, eeOvf) and [5] (overflowed flag); preserve [4] refreshes and [6] overflowEvents
      this.device.queue.writeBuffer(this.pairCountsBuf, 0, this._zeroU32x4);
      this.device.queue.writeBuffer(this.pairCountsBuf, 20, this._zeroU32);
      if (syncRefFromX0) {
        // Sync x_ref xyz from x0 while preserving x_ref.w (is_surf_vert flag)
        const encSync = this.device.createCommandEncoder();
        encSync.copyBufferToBuffer(this.x0Buf, 0, this.readVertsBuf, 0, this.nVerts * 16);
        this.device.queue.submit([encSync.finish()]);
        await this.readVertsBuf.mapAsync(GPUMapMode.READ);
        const x4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
        this.readVertsBuf.unmap();
        for (let i = 0; i < this.nVerts; i++) x4[i * 4 + 3] = this._isSurfVert[i];
        this.device.queue.writeBuffer(this.xRefBuf, 0, x4);
      }
      const enc = this.device.createCommandEncoder();
      enc.clearBuffer(this.contactGradBuf);
      const pass = enc.beginComputePass();
      this._encodeForceDetect(pass, 0);
      pass.end();
      this.device.queue.submit([enc.finish()]);
      const meta = await this.readDatMeta();
      this._overflowed = meta.overflowed;
      if (!meta.overflowed) return meta;
      this.overflowEvents += 1;
      if (!this.config.autoGrowPairs) return meta;
      const needed = Math.max(meta.vtCount, meta.eeCount);
      if (!this._growPairBuffer(needed)) return meta;
    }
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

    const d = [0];
    const enc = this.device.createCommandEncoder();
    const pass = enc.beginComputePass();
    pass.setPipeline(this.pVGrad.grad_reduce_only);
    pass.setBindGroup(0, this.bgVGrad, d);
    pass.dispatchWorkgroups(this.nStatWg);

    pass.setPipeline(this.pEnc.nn_encode);
    pass.setBindGroup(0, this.bgEnc, d);
    pass.dispatchWorkgroups(this.nPoolWg);

    pass.setPipeline(this.pUpd.nn_update);
    pass.setBindGroup(0, this.bgUpd, d);
    pass.dispatchWorkgroups(this.nPoolWg);

    pass.setPipeline(this.pFin.nn_scale_head);
    pass.setBindGroup(0, this.bgFin, d);
    pass.dispatchWorkgroups(1);

    pass.setPipeline(this.pFin.nn_finish);
    pass.setBindGroup(0, this.bgFin, d);
    pass.dispatchWorkgroups(this.nFinWg);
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
    this._writeParams();
    q.writeBuffer(this.xCandBuf, 0, packVec3ToVec4(xCand3, this.nVerts));
    q.writeBuffer(this.inertialBuf, 0, packVec3ToVec4(inertial3, this.nVerts, this.vertexMass));
    if (x03) q.writeBuffer(this.x0Buf, 0, packVec3ToVec4(x03, this.nVerts));

    const d = [0];
    const enc = this.device.createCommandEncoder();
    const pass = enc.beginComputePass();
    pass.setPipeline(this.pTet.tet_forces);
    pass.setBindGroup(0, this.bgTet, d);
    pass.dispatchWorkgroups(Math.ceil(this.nTets / 64));

    pass.setPipeline(this.pVGrad.vertex_grad_reduce);
    pass.setBindGroup(0, this.bgVGrad, d);
    pass.dispatchWorkgroups(this.nStatWg);
    pass.end();

    enc.copyBufferToBuffer(this.gradBuf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    q.submit([enc.finish()]);
    await this.readVertsBuf.mapAsync(GPUMapMode.READ);
    const g4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    this.readVertsBuf.unmap();
    return unpackVec4ToVec3(g4, this.nVerts);
  }

  _datMetaFromCounts(pc) {
    return {
      vtCount: pc[0],
      eeCount: pc[1],
      vtOverflow: pc[2],
      eeOverflow: pc[3],
      totalRefreshes: pc[4],
      overflowed: pc[5] !== 0,
      gpuOverflowEvents: pc[6],
      overflowEvents: this.overflowEvents,
      maxPairs: this.maxPairs,
      bufferGrowCount: this.bufferGrowCount,
      frameOffset: this.frame.offset.slice(),
      frameVelocity: this.frame.velocity.slice(),
    };
  }

  _encodeXpbdUninvert(pass, dynOff, roundPasses, syncX0) {
    const d = [dynOff];
    const wgV = this.nStatWg;
    const wgTet = Math.ceil(this.nTets / 64);
    for (let r = 0; r < roundPasses.length; r++) {
      const nPasses = roundPasses[r];
      pass.setPipeline(r === 0 ? this.pTetXpbd.tet_xpbd_init : this.pTetXpbd.tet_xpbd_init_next);
      pass.setBindGroup(0, this.bgTetXpbd, d);
      if (r === 0) pass.dispatchWorkgroups(wgV);
      else pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);

      pass.setPipeline(this.pTetXpbd.tet_xpbd_accum);
      pass.setBindGroup(0, this.bgTetXpbd, d);
      if (r === 0) pass.dispatchWorkgroups(wgTet);
      else pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 0);

      pass.setPipeline(this.pIterGate.iter_gate_xpbd);
      pass.setBindGroup(0, this.bgIterGate, d);
      pass.dispatchWorkgroups(1);

      pass.setPipeline(this.pTetXpbd.tet_xpbd_step);
      pass.setBindGroup(0, this.bgTetXpbd, d);
      pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);

      for (let xp = 1; xp < nPasses; xp++) {
        pass.setPipeline(this.pTetXpbd.tet_xpbd_accum);
        pass.setBindGroup(0, this.bgTetXpbd, d);
        pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 0);

        pass.setPipeline(this.pTetXpbd.tet_xpbd_step);
        pass.setBindGroup(0, this.bgTetXpbd, d);
        pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);
      }

      pass.setPipeline(this.pTetXpbd.tet_xpbd_finalize);
      pass.setBindGroup(0, this.bgTetXpbd, d);
      pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);

      this._encodeDatProject(pass, false, dynOff, false, true);

      if (syncX0) {
        pass.setPipeline(this.pTetXpbd.tet_xpbd_sync_x0);
        pass.setBindGroup(0, this.bgTetXpbd, d);
        pass.dispatchWorkgroupsIndirect(this.iterIndirectBuf, 12);
      }
    }
  }

  _encodeSubstepIntoPass(pass, dynOff, K) {
    const wgV = this.nStatWg;
    pass.setPipeline(this.pPrepFin.prepare_substep);
    pass.setBindGroup(0, this.bgPrepFin, [dynOff]);
    pass.dispatchWorkgroups(wgV);

    if (this.config.enableDat) {
      if (this.config.enableRigidRef && !this._hasPinned) {
        pass.setPipeline(this.pRigid.rigid_centroids);
        pass.setBindGroup(0, this.bgRigid, [dynOff]);
        pass.dispatchWorkgroups(wgV);
        pass.setPipeline(this.pRigid.rigid_cov);
        pass.setBindGroup(0, this.bgRigid, [dynOff]);
        pass.dispatchWorkgroups(wgV);
        pass.setPipeline(this.pRigid.rigid_solve);
        pass.setBindGroup(0, this.bgRigid, [dynOff]);
        pass.dispatchWorkgroups(1);
        pass.setPipeline(this.pRigid.rigid_plane_check);
        pass.setBindGroup(0, this.bgRigid, [dynOff]);
        pass.dispatchWorkgroups(wgV);
        pass.setPipeline(this.pRigid.rigid_apply);
        pass.setBindGroup(0, this.bgRigid, [dynOff]);
        pass.dispatchWorkgroups(wgV);
      }
      for (let r = 0; r < this.config.predictorDatRounds; r++) {
        this._encodeDatProject(pass, true, dynOff, r > 0);
      }
    }

    const useAdaptiveK = this.config.adaptScaleTol > 0 && this.config.adaptGradTol > 0 && this.config.minIters > 0 && this.config.minIters < K;
    if (useAdaptiveK) {
      pass.setPipeline(this.pIterGate.iter_gate_reset);
      pass.setBindGroup(0, this.bgIterGate, [dynOff]);
      pass.dispatchWorkgroups(1);
    }
    for (let it = 0; it < K; it++) {
      const gated = useAdaptiveK && it >= this.config.minIters;
      this._encodeIteration(pass, dynOff, it, gated);
      if (useAdaptiveK && it >= this.config.minIters - 1 && it < K - 1) {
        pass.setPipeline(this.pIterGate.iter_gate_check);
        pass.setBindGroup(0, this.bgIterGate, [dynOff]);
        pass.dispatchWorkgroups(1);
      }
    }

    pass.setPipeline(this.pPrepFin.finish_substep);
    pass.setBindGroup(0, this.bgPrepFin, [dynOff]);
    pass.dispatchWorkgroups(wgV);

    if (this.config.enableDat && this.config.enableXpbdUninvert) {
      this._encodeXpbdUninvert(pass, dynOff, [8], true);
    }
  }

  _encodeRangeMeasures(pass, dynOff) {
    const d = [dynOff];
    pass.setPipeline(this.pRange.range_part_energy);
    pass.setBindGroup(0, this.bgRange, d);
    pass.dispatchWorkgroups(this.nTetWg);

    pass.setPipeline(this.pRange.range_contact_forces);
    pass.setBindGroup(0, this.bgRange, d);
    pass.dispatchWorkgroups(this.nStatWg);

    pass.setPipeline(this.pRange.range_reduce);
    pass.setBindGroup(0, this.bgRange, d);
    pass.dispatchWorkgroups(1);
  }

  _parseRangeMetrics(f32) {
    const partEnergyJ = [f32[0], f32[1], f32[2], f32[3], f32[4], f32[5], f32[6]];
    const totalEnergyJ = f32[7];
    const partEnergyPerKg = new Array(7);
    for (let p = 0; p < 7; p++) {
      const m = (this.restPartMasses[p] || 0) * this.massScale;
      partEnergyPerKg[p] = m > 0 ? partEnergyJ[p] / m : 0;
    }
    return {
      partEnergyJ,
      totalEnergyJ,
      partEnergyPerKg,
      barrierForce: [f32[8], f32[9], f32[10]],
      barrierContacts: Math.round(f32[11]),
      pusherForceN: f32[12],
      wallRightForceN: f32[13],
      floorForceN: f32[14],
      pusherContacts: Math.round(f32[15]),
    };
  }

  async _stepChunk(
    substeps,
    K,
    chooseFrame,
    { sync = true, readPositions = false, readRangeMetrics = false, maxSubstepsPerSubmit = null, pusherSlots = null } = {}
  ) {
    const savedFrame = this.frame.cloneState();
    const prevFrameVel = [this.frame.velocity[0], this.frame.velocity[1], this.frame.velocity[2]];
    let newVel = [prevFrameVel[0], prevFrameVel[1], prevFrameVel[2]];
    if (chooseFrame && this.config.comoving && !this._overflowed) {
      const base = this.config.frameVelocityMode === "midrange"
        ? this._cachedVelStats.midrange
        : this._cachedVelStats.mean;
      const targetWorld = [
        base[0] + prevFrameVel[0],
        base[1] + prevFrameVel[1],
        base[2] + prevFrameVel[2],
      ];
      newVel = this.frame.choose(targetWorld);
    }
    const hasPusher = (this.config.pusher[1] * this.config.pusher[1] + this.config.pusher[2] * this.config.pusher[2]) > 0.5;
    const hasBarrier = this.config.barrier[1] > this.config.barrier[0] && this.config.barrier[3] > this.config.barrier[2];
    if (this.config.comoving && !this._overflowed && (this.config.enableRoom || hasPusher || hasBarrier)) {
      // Plane approach guard (H2):
      // 1) At frame-choice boundaries, zero any inward normal component of frame velocity when
      //    the fastest limb velocity (vmin/vmax) could reach a room/barrier/pusher plane within the period.
      // 2) On EVERY chunk (even mid-period when chooseFrame == false, e.g. grab-spring whip),
      //    hard-clamp any inward component that would carry the body AABB past a plane
      //    during this chunk, so x0 + frame_offset_next is ALWAYS strictly feasible at s=0.
      const c = this.config;
      const off = this.frame.offset;
      const aabb = this._cachedPosAabb;
      const minX = aabb.min[0] + off[0], minY = aabb.min[1] + off[1], minZ = aabb.min[2] + off[2];
      const maxX = aabb.max[0] + off[0], maxY = aabb.max[1] + off[1], maxZ = aabb.max[2] + off[2];
      const vminW = [
        this._cachedVelStats.vmin[0] + prevFrameVel[0],
        this._cachedVelStats.vmin[1] + prevFrameVel[1],
        this._cachedVelStats.vmin[2] + prevFrameVel[2],
      ];
      const vmaxW = [
        this._cachedVelStats.vmax[0] + prevFrameVel[0],
        this._cachedVelStats.vmax[1] + prevFrameVel[1],
        this._cachedVelStats.vmax[2] + prevFrameVel[2],
      ];
      const horizon = (chooseFrame ? this.frame.period * 1.25 : substeps) * c.dt;
      const gravMargin = 0.5 * Math.abs(c.gravity) * horizon * horizon;
      const grabBonus = c.grabTarget[3] > 0 ? 0.04 : 0.0;
      const margin = 0.005 + grabBonus;
      const vLoY = Math.min(vminW[1], newVel[1]);
      const vHiY = Math.max(vmaxW[1], newVel[1]);
      const vLoX = Math.min(vminW[0], newVel[0]);
      const vHiX = Math.max(vmaxW[0], newVel[0]);
      const vLoZ = Math.min(vminW[2], newVel[2]);
      const vHiZ = Math.max(vmaxW[2], newVel[2]);
      if (c.enableRoom) {
        if (newVel[1] < 0 && (minY - c.floorY) <= (-vLoY) * horizon + gravMargin + margin) {
          newVel[1] = 0.0;
        }
        if (c.ceilY > c.floorY && newVel[1] > 0 && (c.ceilY - maxY) <= vHiY * horizon + gravMargin + margin) {
          newVel[1] = 0.0;
        }
        if (c.roomHx > 0) {
          if (newVel[0] < 0 && (minX + c.roomHx) <= (-vLoX) * horizon + margin) {
            const gap = minX + c.roomHx;
            newVel[0] = (substeps === 1 && gap > margin + 0.002) ? Math.max(newVel[0], -(gap - margin) / c.dt) : 0.0;
          }
          if (newVel[0] > 0 && (c.roomHx - maxX) <= vHiX * horizon + margin) {
            const gap = c.roomHx - maxX;
            newVel[0] = (substeps === 1 && gap > margin + 0.002) ? Math.min(newVel[0], (gap - margin) / c.dt) : 0.0;
          }
        }
        if (c.roomHz > 0) {
          if (newVel[2] < 0 && (minZ + c.roomHz) <= (-vLoZ) * horizon + margin) newVel[2] = 0.0;
          if (newVel[2] > 0 && (c.roomHz - maxZ) <= vHiZ * horizon + margin) newVel[2] = 0.0;
        }
        if (c.plate[3] > 0 && newVel[1] > 0 && (c.plate[1] - maxY) <= vHiY * horizon + gravMargin + margin) {
          newVel[1] = 0.0;
        }
      }
      if (hasBarrier) {
        const bx0 = c.barrier[0], bx1 = c.barrier[1], by0 = c.barrier[2], by1 = c.barrier[3];
        const yOverlap = maxY >= by0 - 0.08 && minY <= by1 + 0.08;
        const xOverlap = maxX >= bx0 - 0.08 && minX <= bx1 + 0.08;
        if (yOverlap) {
          if (newVel[0] > 0 && maxX <= bx0 + 0.02 && (bx0 - maxX) <= vHiX * horizon + margin) {
            const gap = bx0 - maxX;
            newVel[0] = (substeps === 1 && gap > margin + 0.002) ? Math.min(newVel[0], (gap - margin) / c.dt) : 0.0;
          }
          if (newVel[0] < 0 && minX >= bx1 - 0.02 && (minX - bx1) <= (-vLoX) * horizon + margin) {
            const gap = minX - bx1;
            newVel[0] = (substeps === 1 && gap > margin + 0.002) ? Math.max(newVel[0], -(gap - margin) / c.dt) : 0.0;
          }
        }
        if (xOverlap) {
          if (newVel[1] < 0 && minY >= by1 - 0.02 && (minY - by1) <= (-vLoY) * horizon + gravMargin + margin) {
            const gap = minY - by1;
            newVel[1] = (substeps === 1 && gap > margin + 0.002) ? Math.max(newVel[1], -(gap - margin) / c.dt) : 0.0;
          }
          if (newVel[1] > 0 && maxY <= by0 + 0.02 && (by0 - maxY) <= vHiY * horizon + gravMargin + margin) {
            newVel[1] = 0.0;
          }
        }
      }
      if (hasPusher) {
        // Keep co-moving frame from drifting behind an active pusher plane
        const pnx = c.pusher[1], pny = c.pusher[2];
        const vn = newVel[0] * pnx + newVel[1] * pny;
        if (vn < 0) {
          newVel[0] -= vn * pnx;
          newVel[1] -= vn * pny;
        }
      }
    }
    const velShift = [
      newVel[0] - prevFrameVel[0],
      newVel[1] - prevFrameVel[1],
      newVel[2] - prevFrameVel[2],
    ];
    this.frame.velocity = newVel;
    const chosenVel = [this.frame.velocity[0], this.frame.velocity[1], this.frame.velocity[2]];
    const offsets = this.config.comoving
      ? this.frame.advance(substeps)
      : Array.from({ length: substeps + 1 }, () => [this.frame.offset[0], this.frame.offset[1], this.frame.offset[2]]);

    for (let s = 0; s < substeps; s++) {
      const stepDelta = [
        offsets[s + 1][0] - offsets[s][0],
        offsets[s + 1][1] - offsets[s][1],
        offsets[s + 1][2] - offsets[s][2],
      ];
      const pSlot = pusherSlots ? pusherSlots[s] : null;
      this._writeParamsSlot(s, offsets[s + 1], stepDelta, s === 0 ? velShift : [0, 0, 0], pSlot);
    }
    this.device.queue.writeBuffer(this.paramsBuf, 0, this._paramsBatchRaw, 0, substeps * PARAMS_SLOT_STRIDE);
    // Reset substeps_completed counter pair_counts[7] = 0
    this.device.queue.writeBuffer(this.pairCountsBuf, 28, this._zeroU32);

    const sliceLimit = maxSubstepsPerSubmit != null
      ? Math.max(0, Math.trunc(maxSubstepsPerSubmit))
      : this.config.maxSubstepsPerSubmit;
    const perSubmit = sliceLimit > 0 ? Math.min(substeps, sliceLimit) : substeps;
    const nSlices = Math.ceil(substeps / perSubmit);
    const tsSlices = this.hasTimestamp ? Math.min(nSlices, Math.floor(this.maxTimestamps / 2)) : 0;

    for (let slice = 0; slice < nSlices; slice++) {
      const subStart = slice * perSubmit;
      const subEnd = Math.min(substeps, subStart + perSubmit);
      const isLast = slice === nSlices - 1;
      const enc = this.device.createCommandEncoder();
      enc.clearBuffer(this.contactGradBuf);
      const passDesc = slice < tsSlices
        ? { timestampWrites: { querySet: this.querySet, beginningOfPassWriteIndex: slice * 2, endOfPassWriteIndex: slice * 2 + 1 } }
        : undefined;
      const pass = enc.beginComputePass(passDesc);
      for (let sub = subStart; sub < subEnd; sub++) {
        this._encodeSubstepIntoPass(pass, sub * PARAMS_SLOT_STRIDE, K);
      }
      if (isLast && sync && readRangeMetrics) {
        this._encodeRangeMeasures(pass, (subEnd - 1) * PARAMS_SLOT_STRIDE);
      }
      pass.end();

      if (isLast) {
        if (tsSlices > 0) {
          enc.resolveQuerySet(this.querySet, 0, tsSlices * 2, this.tsResolveBuf, 0);
          enc.copyBufferToBuffer(this.tsResolveBuf, 0, this.tsReadBuf, 0, tsSlices * 16);
        }
        if (sync) {
          enc.copyBufferToBuffer(this.pairCountsBuf, 0, this.readSmallBuf, 0, 32);
          enc.copyBufferToBuffer(this.velStatsBuf, 0, this.readSmallBuf, 32, this.velStatsBytes);
          if (readRangeMetrics) {
            enc.copyBufferToBuffer(this.rangePartialsBuf, 0, this.readSmallBuf, 32 + this.velStatsBytes, 64);
          }
          if (readPositions) {
            enc.copyBufferToBuffer(this.x0Buf, 0, this.readVertsBuf, 0, this.nVerts * 16);
          }
        }
      }
      this.device.queue.submit([enc.finish()]);
    }

    if (!sync) {
      this.stepIndex += substeps;
      return { gpuMs: null, completed: substeps, overflowed: false, positions: null, datMeta: null };
    }

    const maps = [this.readSmallBuf.mapAsync(GPUMapMode.READ)];
    if (readPositions) maps.push(this.readVertsBuf.mapAsync(GPUMapMode.READ));
    if (tsSlices > 0) maps.push(this.tsReadBuf.mapAsync(GPUMapMode.READ));
    await Promise.all(maps);

    const smallBytes = 32 + this.velStatsBytes + (readRangeMetrics ? 64 : 0);
    const smallCopy = this.readSmallBuf.getMappedRange(0, smallBytes).slice(0);
    this.readSmallBuf.unmap();
    const pc = new Uint32Array(smallCopy, 0, 8);
    const vStats = new Float32Array(smallCopy, 32, this.velStatsBytes / 4);
    this._updateVelStatsFromGpu(vStats);
    const rangeMetrics = readRangeMetrics
      ? this._parseRangeMetrics(new Float32Array(smallCopy, 32 + this.velStatsBytes, 16))
      : null;

    let x4 = null;
    if (readPositions) {
      x4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
      this.readVertsBuf.unmap();
    }

    let gpuMs = null;
    if (tsSlices > 0) {
      const ns = new BigInt64Array(this.tsReadBuf.getMappedRange(0, tsSlices * 16).slice(0));
      this.tsReadBuf.unmap();
      let totalNs = 0n;
      for (let s = 0; s < tsSlices; s++) totalNs += ns[s * 2 + 1] - ns[s * 2];
      gpuMs = Number(totalNs) / 1e6;
    }

    const overflowed = this.config.enableDat !== 0 && pc[5] !== 0;
    const completed = overflowed ? Math.min(substeps, pc[7]) : substeps;
    const wasOverflowed = this._overflowed;
    this._overflowed = overflowed;

    if (overflowed) {
      // Keep frame strictly synchronized with completed substeps on GPU!
      this.frame.restoreState(savedFrame);
      if (!wasOverflowed && this.config.comoving) {
        this.frame.velocity = chosenVel;
        if (completed > 0) this.frame.advance(completed);
      }
      this.stepIndex += completed;
      return {
        gpuMs,
        completed,
        overflowed: true,
        vtCount: pc[0],
        eeCount: pc[1],
        positions: x4 ? unpackVec4ToVec3(x4, this.nVerts, this.frame.offset) : null,
        datMeta: this._datMetaFromCounts(pc),
        rangeMetrics,
      };
    }

    this.stepIndex += substeps;
    return {
      gpuMs,
      completed: substeps,
      overflowed: false,
      positions: x4 ? unpackVec4ToVec3(x4, this.nVerts, this.frame.offset) : null,
      datMeta: this._datMetaFromCounts(pc),
      rangeMetrics,
    };
  }

  /**
   * Step `nSubsteps` substeps of `K` iterations each.
   * Honors MovingFrame.schedule so stepSubsteps(5) and 5x stepSubsteps(1) run identical dynamics.
   * Automatically handles safe overflow freeze -> buffer grow -> re-detect -> complete remaining substeps.
   * When `readPositions: true`, copies x0Buf in the final command buffer so callers get
   * `{ gpuMs, positions, datMeta }` in a single GPU->CPU sync roundtrip.
   */
  async stepSubsteps(
    nSubsteps = 5,
    K = 10,
    { sync = true, profileOneIter = false, readPositions = false, readRangeMetrics = false, maxSubstepsPerSubmit = null, pusherSlots = null } = {}
  ) {
    if (profileOneIter && this.hasTimestamp) {
      this._writeParams();
      const enc = this.device.createCommandEncoder();
      enc.clearBuffer(this.contactGradBuf);
      const wgV = this.nStatWg;
      const d = [0];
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
        p.setPipeline(this.pTet.tet_forces); p.setBindGroup(0, this.bgTet, d);
        p.dispatchWorkgroups(Math.ceil(this.nTets / 64));
      });
      if (this.config.enableSelfContact) {
        runPass("self_contact_grad", (p) => {
          p.setPipeline(this.pScGrad.self_contact_vt_grad); p.setBindGroup(0, this.bgScGrad, d);
          p.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 0);
          p.setPipeline(this.pScGrad.self_contact_ee_grad); p.setBindGroup(0, this.bgScGrad, d);
          p.dispatchWorkgroupsIndirect(this.indirectArgsBuf, 12);
        });
      }
      runPass("vertex_grad_reduce", (p) => {
        p.setPipeline(this.pVGrad.vertex_grad_reduce); p.setBindGroup(0, this.bgVGrad, d);
        p.dispatchWorkgroups(wgV);
      });
      runPass("nn_encode", (p) => {
        p.setPipeline(this.pEnc.nn_encode); p.setBindGroup(0, this.bgEnc, d);
        p.dispatchWorkgroups(this.nPoolWg);
      });
      runPass("nn_update", (p) => {
        p.setPipeline(this.pUpd.nn_update); p.setBindGroup(0, this.bgUpd, d);
        p.dispatchWorkgroups(this.nPoolWg);
      });
      runPass("nn_finish", (p) => {
        p.setPipeline(this.pFin.nn_scale_head); p.setBindGroup(0, this.bgFin, d);
        p.dispatchWorkgroups(1);
        p.setPipeline(this.pFin.nn_finish); p.setBindGroup(0, this.bgFin, d);
        p.dispatchWorkgroups(this.nFinWg);
      });
      if (this.config.enableDat) {
        runPass("dat_project", (p) => { this._encodeDatProject(p, false, 0); });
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

    if (nSubsteps <= 0) {
      return {
        gpuMs: 0,
        overflowed: false,
        overflowRecovered: false,
        positions: readPositions ? await this.readPositionsMorton() : null,
        datMeta: readPositions ? await this.readDatMeta() : null,
      };
    }

    let totalGpuMs = 0;
    let hasGpuMs = false;
    let overflowRecovered = false;
    let remaining = nSubsteps;
    let retries = 0;
    let lastPositions = null;
    let lastDatMeta = null;
    let lastRangeMetrics = null;
    let slotCursor = 0;

    while (remaining > 0) {
      const parts = this.config.comoving
        ? this.frame.schedule(this.stepIndex, remaining)
        : [{ choose: false, substeps: Math.min(remaining, MAX_BATCH_SUBSTEPS) }];
      const part = parts[0];
      const batch = Math.min(part.substeps, MAX_BATCH_SUBSTEPS);
      const isFinalBatch = batch === remaining;
      const chunkPushers = pusherSlots ? pusherSlots.slice(slotCursor, slotCursor + batch) : null;
      const res = await this._stepChunk(batch, K, part.choose, {
        sync,
        readPositions: readPositions && isFinalBatch,
        readRangeMetrics: readRangeMetrics && isFinalBatch,
        maxSubstepsPerSubmit,
        pusherSlots: chunkPushers,
      });
      if (res.gpuMs != null) {
        totalGpuMs += res.gpuMs;
        hasGpuMs = true;
      }
      if (res.positions) lastPositions = res.positions;
      if (res.datMeta) lastDatMeta = res.datMeta;
      if (res.rangeMetrics) lastRangeMetrics = res.rangeMetrics;
      remaining -= res.completed;
      slotCursor += res.completed;

      if (res.overflowed) {
        this.overflowEvents += 1;
        if (!this.config.autoGrowPairs || retries >= 4) {
          // Stay safely frozen (zero penetration hole!)
          if (readPositions && !lastPositions) lastPositions = await this.readPositionsMorton();
          return {
            gpuMs: hasGpuMs ? totalGpuMs : null,
            overflowed: true,
            overflowRecovered,
            positions: lastPositions,
            datMeta: lastDatMeta,
          };
        }
        retries += 1;
        const needed = Math.max(res.vtCount || 0, res.eeCount || 0, this.maxPairs + 1);
        const grew = this._growPairBuffer(needed);
        if (!grew) {
          if (readPositions && !lastPositions) lastPositions = await this.readPositionsMorton();
          return {
            gpuMs: hasGpuMs ? totalGpuMs : null,
            overflowed: true,
            overflowRecovered,
            positions: lastPositions,
            datMeta: lastDatMeta,
          };
        }
        const meta = await this.forceDetect({ syncRefFromX0: true });
        lastDatMeta = meta;
        if (meta.overflowed) {
          if (readPositions && !lastPositions) lastPositions = await this.readPositionsMorton();
          return {
            gpuMs: hasGpuMs ? totalGpuMs : null,
            overflowed: true,
            overflowRecovered,
            positions: lastPositions,
            datMeta: lastDatMeta,
          };
        }
        overflowRecovered = true;
      }
    }

    if (!sync) return null;
    if (readPositions && !lastPositions) lastPositions = await this.readPositionsMorton();
    if (readRangeMetrics && !lastRangeMetrics) lastRangeMetrics = await this.readRangeMetrics();
    return {
      gpuMs: hasGpuMs ? totalGpuMs : null,
      overflowed: false,
      overflowRecovered,
      positions: lastPositions,
      datMeta: lastDatMeta,
      rangeMetrics: lastRangeMetrics,
    };
  }

  /**
   * Read per-part Stable Neo-Hookean elastic energy (J and J/kg) and active
   * barrier / pusher / wall / floor contact forces directly from the GPU solver.
   */
  async readRangeMetrics() {
    this._writeParams();
    const enc = this.device.createCommandEncoder();
    const pass = enc.beginComputePass();
    this._encodeRangeMeasures(pass, 0);
    pass.end();
    enc.copyBufferToBuffer(this.rangePartialsBuf, 0, this.readSmallBuf, 0, 64);
    this.device.queue.submit([enc.finish()]);
    await this.readSmallBuf.mapAsync(GPUMapMode.READ);
    const f32 = new Float32Array(this.readSmallBuf.getMappedRange(0, 64).slice(0));
    this.readSmallBuf.unmap();
    return this._parseRangeMetrics(f32);
  }

  /**
   * Read world positions in Morton vertex order (adds co-moving frame offset).
   */
  async readPositionsMorton() {
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(this.x0Buf, 0, this.readVertsBuf, 0, this.nVerts * 16);
    this.device.queue.submit([enc.finish()]);
    await this.readVertsBuf.mapAsync(GPUMapMode.READ);
    const x4 = new Float32Array(this.readVertsBuf.getMappedRange().slice(0));
    this.readVertsBuf.unmap();
    return unpackVec4ToVec3(x4, this.nVerts, this.frame.offset);
  }

  /**
   * Read world positions in original mesh vertex order.
   */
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

  /**
   * Read world positions, world velocity, and logScale (Morton order).
   */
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
      positions: unpackVec4ToVec3(x4, this.nVerts, this.frame.offset),
      velocity: unpackVec4ToVec3(v4, this.nVerts, this.frame.velocity),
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
      overflowed: m[5] !== 0,
      gpuOverflowEvents: m[6],
      overflowEvents: this.overflowEvents,
      maxPairs: this.maxPairs,
      bufferGrowCount: this.bufferGrowCount,
      frameOffset: this.frame.offset.slice(),
      frameVelocity: this.frame.velocity.slice(),
    };
  }

  destroy() {
    const bufs = [
      this.paramsBuf, this.weightsFp32Buf, this.tetsBuf, this.tetRestBuf, this.tetPartBuf,
      this.vTetCsrBuf, this.graphCsrBuf, this.surfTopoBuf, this.x0Buf, this.velBuf,
      this.inertialBuf, this.xCandBuf, this.xRefBuf, this.gradBuf, this.lastGradBuf,
      this.lastUpdBuf, this.dirOrDispBuf, this.velStatsBuf, this.tetGradBuf, this.contactGradBuf,
      this.statAndLsBuf, this.h0Buf, this.vBuf, this.poolPartialsBuf, this.rangePartialsBuf,
      this.faceSpheresBuf, this.edgeSpheresBuf, this.pairsBuf, this.fractionsBuf, this.datStepBuf,
      this.pairCountsBuf, this.indirectArgsBuf, this.iterIndirectBuf, this.rigidPartialsBuf, this.readVertsBuf, this.readSmallBuf,
    ];
    if (this.weightsMainBuf !== this.weightsFp32Buf) bufs.push(this.weightsMainBuf);
    if (this.hasTimestamp) {
      this.querySet.destroy();
      bufs.push(this.tsResolveBuf, this.tsReadBuf);
    }
    for (const b of bufs) b.destroy();
  }
}
