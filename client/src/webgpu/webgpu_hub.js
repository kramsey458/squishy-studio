/**
 * Socket-shaped WebGPU NeDO bridge for Squishy Studio's client.
 *
 * Implements the exact MessagePort contract consumed by LocalHub / LocalSocket
 * (client/src/local_socket.js) so the existing client (main.js, scene.js,
 * protocol.js, face_rig.js, audio.js) can run directly on real WebGPU NeDO
 * physics with zero changes to existing client files:
 *
 *   import { setSocketFactory } from "./connection.js";
 *   import { LocalHub } from "./local_socket.js";
 *   import { WebGpuPort } from "./webgpu/webgpu_hub.js";
 *   const hub = new LocalHub(new WebGpuPort({ bundleBaseUrl: "./webgpu/" }));
 *   setSocketFactory((url) => hub.open(url));
 */

import {
  DEFAULT_QUANT,
  DEFAULT_RECORDS,
  MSG,
  PROTOCOL_VERSION,
  pad4,
} from "../protocol.js";
import { MATERIAL_PRESETS, WebGpuNedoSolver } from "./solver.js";

const textEncoder = new TextEncoder();
const textDecoder = new TextDecoder("utf-8");

function encodeJsonFrame(msgType, payload, flags = 0) {
  const body = textEncoder.encode(JSON.stringify(payload));
  const buf = new ArrayBuffer(4 + body.byteLength);
  const dv = new DataView(buf);
  dv.setUint8(0, PROTOCOL_VERSION);
  dv.setUint8(1, msgType);
  dv.setUint16(2, flags, true);
  new Uint8Array(buf, 4).set(body);
  return buf;
}

function encodeTopologyFrame(topoEpoch, restOrig3, facesOrig3) {
  const nVerts = restOrig3.length / 3;
  const nTris = facesOrig3.length / 3;
  const triBytes = pad4(12 * nTris);
  const posBytes = pad4(12 * nVerts);
  const weldBytes = pad4(4 * nVerts);
  const pieceBytes = pad4(2 * nVerts);
  const bodyBytes = pad4(nVerts);
  const partBytes = pad4(nVerts);
  const matBytes = pad4(nTris);
  const total = 24 + triBytes + posBytes + weldBytes + pieceBytes + bodyBytes + partBytes + matBytes;

  const buf = new ArrayBuffer(total);
  const dv = new DataView(buf);
  dv.setUint8(0, PROTOCOL_VERSION);
  dv.setUint8(1, MSG.TOPOLOGY);
  dv.setUint16(2, 0, true);
  dv.setUint32(4, topoEpoch, true);
  dv.setUint32(8, nVerts, true);
  dv.setUint32(12, nTris, true);
  dv.setUint32(16, 1, true); // n_bodies = 1 (Boop)
  dv.setUint32(20, 0, true);

  let off = 24;
  new Uint32Array(buf, off, facesOrig3.length).set(facesOrig3);
  off += triBytes;
  new Float32Array(buf, off, restOrig3.length).set(restOrig3);
  off += posBytes;
  const weld = new Uint32Array(buf, off, nVerts);
  for (let i = 0; i < nVerts; i++) weld[i] = i;
  // piece (0), body (0), part (0), tri_material (0) stay zero-initialized.
  return buf;
}

function encodeSnapshotFrame(frame, topoEpoch, lastInputSeq, simTime, frameMs, gravityY, posOrig3) {
  const nVerts = posOrig3.length / 3;
  const bodyBytes = DEFAULT_RECORDS.body; // 16 bytes for 1 body
  const posBytes = pad4(12 * nVerts);
  const total = 68 + bodyBytes + posBytes;

  const buf = new ArrayBuffer(total);
  const dv = new DataView(buf);
  dv.setUint8(0, PROTOCOL_VERSION);
  dv.setUint8(1, MSG.SNAPSHOT);
  dv.setUint16(2, 0, true); // f32 positions (SNAP_FLAG.U16_POS = 0)
  dv.setUint32(4, frame, true);
  dv.setUint32(8, topoEpoch, true);
  dv.setUint32(12, lastInputSeq, true);
  dv.setFloat64(16, simTime, true);
  dv.setFloat64(24, performance.now() / 1000, true);
  dv.setFloat32(32, 1.0, true);
  dv.setFloat32(36, frameMs, true);
  dv.setFloat32(40, 0.0, true);
  dv.setFloat32(44, -gravityY, true);
  dv.setFloat32(48, 0.0, true);
  dv.setUint32(52, nVerts, true);
  dv.setUint16(56, 1, true); // n_bodies = 1
  dv.setUint16(58, 0, true); // n_anchors
  dv.setUint16(60, 0, true); // n_props
  dv.setUint16(62, 0, true); // n_markers
  dv.setUint16(64, 0, true); // n_events
  dv.setUint16(66, 0, true);

  // 16-byte BodyRecord (body_id=0, piece_count=1, flags=0, com=0)
  dv.setUint8(68, 0);
  dv.setUint8(69, 1);
  dv.setUint16(70, 0, true);
  new Float32Array(buf, 68 + bodyBytes, posOrig3.length).set(posOrig3);
  return buf;
}

/**
 * In-page or Worker MessagePort-shaped endpoint compatible with LocalHub.
 */
export class WebGpuPort extends EventTarget {
  /**
   * @param {object} opts
   * @param {string} [opts.bundleBaseUrl] - base URL serving boop_mesh.json/.bin and nedo_weights*.bin
   * @param {number} [opts.substeps] - substeps per 60 Hz frame (default 5)
   * @param {number} [opts.iterations] - solver iterations per substep (default 10)
   * @param {boolean} [opts.enableDat] - enable full self-contact + DAT (default true)
   * @param {number} [opts.queryRadius] - DAT query radius in metres (default 0.015)
   */
  constructor(opts = {}) {
    super();
    this.bundleBaseUrl = (opts.bundleBaseUrl || "./bundle/").replace(/\/?$/, "/");
    this.substeps = opts.substeps ?? 5;
    this.iterations = opts.iterations ?? 10;
    this.enableDat = opts.enableDat ?? true;
    this.queryRadius = opts.queryRadius ?? 0.015;
    this.preset = opts.preset || "gummy";
    this.liveGen = 0;
    this.pendingGen = 0;
    this.booted = false;
    this.frame = 0;
    this.simTime = 0;
    this.lastInputSeq = 0;
    this.solver = null;
    this.restOrig = null;
    this.facesOrig = null;
    this._running = false;
    this._bootPromise = this._boot();
  }

  start() {}

  _emit(data) {
    this.dispatchEvent(new MessageEvent("message", { data }));
  }

  async _boot() {
    try {
      this._emit({ t: "progress", fraction: 0.1, detail: "Requesting WebGPU adapter" });
      if (!navigator.gpu) throw new Error("WebGPU (navigator.gpu) is not available in this browser");
      const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
      if (!adapter) throw new Error("No WebGPU GPU adapter found");
      const reqFeatures = [];
      if (adapter.features.has("shader-f16")) reqFeatures.push("shader-f16");
      if (adapter.features.has("timestamp-query")) reqFeatures.push("timestamp-query");
      const device = await adapter.requestDevice({ requiredFeatures: reqFeatures });

      this._emit({ t: "progress", fraction: 0.4, detail: "Loading Boop mesh & NeDO weights (1.9 MB)" });
      const base = this.bundleBaseUrl;
      const [meshMeta, meshBin, w32Bin, w16Bin] = await Promise.all([
        fetch(base + "boop_mesh.json").then((r) => r.json()),
        fetch(base + "boop_mesh.bin").then((r) => r.arrayBuffer()),
        fetch(base + "nedo_weights.bin").then((r) => r.arrayBuffer()),
        fetch(base + "nedo_weights_f16.bin").then((r) => r.arrayBuffer()).catch(() => null),
      ]);

      this._emit({ t: "progress", fraction: 0.8, detail: "Compiling WGSL physics & neural pipelines" });
      this.solver = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
        useF16: Boolean(w16Bin && device.features.has("shader-f16")),
        weightsFp16Bin: w16Bin,
        enableRoom: true,
        enableSelfContact: this.enableDat,
        enableDat: this.enableDat,
        queryRadius: this.queryRadius,
      });
      this.solver.setMaterial(this.preset);

      // Reconstruct original-order rest positions & surface faces for TOPOLOGY frame
      const n = this.solver.nVerts;
      this.restOrig = new Float32Array(n * 3);
      for (let orig = 0; orig < n; orig++) {
        const m = this.solver.invPerm[orig];
        this.restOrig[orig * 3] = this.solver.restMorton[m * 3];
        this.restOrig[orig * 3 + 1] = this.solver.restMorton[m * 3 + 1];
        this.restOrig[orig * 3 + 2] = this.solver.restMorton[m * 3 + 2];
      }
      const fM = this.solver.facesMorton;
      this.facesOrig = new Uint32Array(fM.length);
      for (let i = 0; i < fM.length; i++) {
        this.facesOrig[i] = this.solver.perm[fM[i]];
      }

      await this.resetDrop(0.6);
      this.booted = true;
      this._emit({ t: "progress", fraction: 1.0, detail: "WebGPU NeDO ready" });
      if (this.pendingGen) {
        const g = this.pendingGen;
        this.pendingGen = 0;
        this._open(g);
      }
    } catch (err) {
      this._emit({ t: "fatal", detail: err?.message || String(err) });
    }
  }

  async resetDrop(dropHeight = 0.6) {
    const n = this.solver.nVerts;
    let minY = Infinity;
    for (let i = 0; i < n; i++) minY = Math.min(minY, this.restOrig[i * 3 + 1]);
    const pos = new Float32Array(n * 3);
    const vel = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      pos[i * 3] = this.restOrig[i * 3];
      pos[i * 3 + 1] = this.restOrig[i * 3 + 1] - minY + dropHeight;
      pos[i * 3 + 2] = this.restOrig[i * 3 + 2];
    }
    this.solver.setStateOriginal(pos, vel);
    if (this.enableDat) await this.solver.forceDetect();
    this.frame = 0;
    this.simTime = 0;
  }

  _open(gen) {
    this.liveGen = gen;
    this._emit({ t: "open", gen });
    const hello = encodeJsonFrame(MSG.HELLO, {
      protocol: PROTOCOL_VERSION,
      build: "webgpu-nedo",
      backend: this.solver.useF16 ? "webgpu-nedo-f16" : "webgpu-nedo-f32",
      caps: { tick_hz: 60, tearing: "none", position_encoding: "f32" },
      records: DEFAULT_RECORDS,
      quant: DEFAULT_QUANT,
      presets: Object.keys(MATERIAL_PRESETS),
    });
    const topo = encodeTopologyFrame(1, this.restOrig, this.facesOrig);
    const scene = encodeJsonFrame(MSG.SCENE, {
      room: { floor_y: 0, ceil_y: 2.0, half_x: 1.4, half_z: 1.0 },
      preset: this.preset,
    });
    const status = encodeJsonFrame(MSG.STATUS, { state: "ready", fraction: 1.0, detail: "WebGPU NeDO" });
    this._emit({ t: "frames", gen, bufs: [hello, topo, scene, status] });
    this._startLoop();
  }

  async _startLoop() {
    if (this._running) return;
    this._running = true;
    while (this._running && this.liveGen) {
      const t0 = performance.now();
      await this.solver.stepSubsteps(this.substeps, this.iterations, { sync: true });
      const posOrig = await this.solver.readPositionsOriginal();
      const dtMs = performance.now() - t0;
      this.frame += 1;
      this.simTime += this.substeps * this.solver.config.dt;
      if (this.liveGen) {
        const snap = encodeSnapshotFrame(
          this.frame, 1, this.lastInputSeq, this.simTime, dtMs, this.solver.config.gravity, posOrig
        );
        this._emit({ t: "frames", gen: this.liveGen, bufs: [snap] });
      }
      const sleepMs = Math.max(0, 16.667 - (performance.now() - t0));
      await new Promise((r) => setTimeout(r, sleepMs));
    }
    this._running = false;
  }

  postMessage(msg) {
    if (!msg || typeof msg !== "object") return;
    if (msg.t === "connect") {
      if (this.booted) this._open(msg.gen);
      else this.pendingGen = msg.gen;
    } else if (msg.t === "close") {
      if (msg.gen === this.liveGen) {
        this.liveGen = 0;
        this._running = false;
      }
    } else if (msg.t === "send" && msg.gen === this.liveGen && this.solver) {
      const dv = new DataView(msg.buf);
      if (dv.byteLength < 4) return;
      const type = dv.getUint8(1);
      if (type === MSG.COMMAND) {
        try {
          const cmd = JSON.parse(textDecoder.decode(new Uint8Array(msg.buf, 4)));
          if (cmd.cmd === "preset" && MATERIAL_PRESETS[cmd.preset]) {
            this.preset = cmd.preset;
            this.solver.setMaterial(cmd.preset);
          } else if (cmd.cmd === "reset") {
            this.resetDrop(cmd.height ?? 0.6);
          }
        } catch {
          // ignore malformed command
        }
      }
    }
  }
}
