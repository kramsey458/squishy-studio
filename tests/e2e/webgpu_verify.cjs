// SPDX-License-Identifier: Apache-2.0
// Comprehensive WebGPU NeDO verification, substep dump, overflow, wall-throw,
// 20 s violent grab-and-throw play, and playable webgpu.html E2E suite.
//
// Usage:
//   node tests/e2e/webgpu_verify.cjs --bundle out/bundle --preview out/preview --out out/webgpu_verify.json --dump-dir out/dumps
"use strict";

let chromium;
try {
  ({ chromium } = require("playwright"));
} catch {
  ({ chromium } = require("playwright-core"));
}
const http = require("http");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}

const BUNDLE_DIR = path.resolve(arg("--bundle", "out/bundle"));
const PREVIEW_DIR = path.resolve(arg("--preview", "out/preview"));
const OUT_FILE = path.resolve(arg("--out", "out/webgpu_verify.json"));
const DUMP_DIR = path.resolve(arg("--dump-dir", "out/dumps"));
const REPO_ROOT = process.cwd();

fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true });
fs.mkdirSync(DUMP_DIR, { recursive: true });
for (const f of fs.readdirSync(DUMP_DIR)) {
  if (f.endsWith(".f32")) fs.unlinkSync(path.join(DUMP_DIR, f));
}

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".bin": "application/octet-stream",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".wasm": "application/wasm",
};

function startStaticServer() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const urlPath = (req.url || "/").split("?")[0];
      if (req.method === "POST" && urlPath.startsWith("/dump/")) {
        const fname = path.basename(urlPath);
        if (!fname.endsWith(".f32")) {
          res.writeHead(400);
          res.end("bad dump name");
          return;
        }
        const chunks = [];
        req.on("data", (c) => chunks.push(c));
        req.on("end", () => {
          fs.appendFileSync(path.join(DUMP_DIR, fname), Buffer.concat(chunks));
          res.writeHead(200);
          res.end("ok");
        });
        return;
      }

      if (urlPath === "/") {
        res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
        res.end(`<!doctype html><html><body>
          <canvas id="c" width="640" height="480"></canvas>
          <script type="module">
            import * as solverMod from "/client/src/webgpu/solver.js";
            import * as hubMod from "/client/src/webgpu/webgpu_hub.js";
            import * as protoMod from "/client/src/protocol.js";
            window.__webgpuMods = { solverMod, hubMod, protoMod };
          </script>
        </body></html>`);
        return;
      }

      let filePath = null;
      if (urlPath.startsWith("/bundle/")) {
        filePath = path.join(BUNDLE_DIR, path.basename(urlPath));
      } else if (urlPath.startsWith("/preview/")) {
        const rel = urlPath.slice("/preview/".length) || "index.html";
        filePath = path.join(PREVIEW_DIR, ...rel.split("/").filter(Boolean));
      } else if (urlPath.startsWith("/client/src/webgpu/")) {
        filePath = path.join(REPO_ROOT, "client", "src", "webgpu", path.basename(urlPath));
      } else if (urlPath.startsWith("/client/src/")) {
        filePath = path.join(REPO_ROOT, "client", "src", path.basename(urlPath));
      }

      if (!filePath || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        res.writeHead(404);
        res.end("not found");
        return;
      }
      const ext = path.extname(filePath);
      res.writeHead(200, { "Content-Type": MIME[ext] || "application/octet-stream" });
      fs.createReadStream(filePath).pipe(res);
    });
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      resolve({ srv, baseUrl: `http://127.0.0.1:${addr.port}` });
    });
  });
}

(async () => {
  const { srv, baseUrl } = await startStaticServer();
  let browser;
  try {
    const args = process.platform === "darwin"
      ? ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"]
      : ["--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"];
    const launchOpts = { headless: true, args };
    if (process.platform === "win32") launchOpts.channel = "chrome";
    browser = await chromium.launch(launchOpts);
    const ctx = await browser.newContext({ viewport: { width: 1024, height: 700 } });
    const page = await ctx.newPage();
    page.on("console", (m) => {
      if (m.type() === "error" || m.type() === "warning") console.log("[browser]", m.type(), m.text());
    });
    page.on("pageerror", (e) => console.log("[pageerror]", e.message));
    await page.goto(`${baseUrl}/`);
    await page.waitForFunction(() => Boolean(window.__webgpuMods), null, { timeout: 15000 });

    const report = await page.evaluate(async () => {
      const { solverMod, hubMod, protoMod } = window.__webgpuMods;
      const { WebGpuNedoSolver } = solverMod;
      const {
        WebGpuAdaptiveController,
        WebGpuProtocolSession,
        WebGpuSolverBackend,
        WEBGPU_ADAPT_TIERS,
        formatAdapterName,
        ROOM_MIN,
        ROOM_MAX,
      } = hubMod;
      const { BTN, encodeCommand, encodeInput } = protoMod;

      if (!navigator.gpu) throw new Error("navigator.gpu unavailable");
      const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
      if (!adapter) throw new Error("no WebGPU adapter");

      const reqFeatures = [];
      if (adapter.features.has("shader-f16")) reqFeatures.push("shader-f16");
      if (adapter.features.has("timestamp-query")) reqFeatures.push("timestamp-query");
      const device = await adapter.requestDevice({ requiredFeatures: reqFeatures });
      const gpuErrors = [];
      device.addEventListener("uncapturederror", (e) => gpuErrors.push(e.error.message));

      const [meshMeta, meshBin, w32Bin, w16Bin, refMeta, refBin] = await Promise.all([
        fetch("/bundle/boop_mesh.json").then((r) => r.json()),
        fetch("/bundle/boop_mesh.bin").then((r) => r.arrayBuffer()),
        fetch("/bundle/nedo_weights.bin").then((r) => r.arrayBuffer()),
        fetch("/bundle/nedo_weights_f16.bin").then((r) => r.arrayBuffer()),
        fetch("/bundle/ref_vectors.json").then((r) => r.json()),
        fetch("/bundle/ref_vectors.bin").then((r) => r.arrayBuffer()),
      ]);

      const nVerts = meshMeta.n_verts;
      const getRef = (name) => {
        const info = refMeta.arrays[name];
        return new Float32Array(refBin, info.byteOffset, info.byteLength / 4);
      };

      // Buffered binary dumper via raw HTTP POST (zero base64 overhead)
      function makeDumper(filename, flushCount = 60) {
        let buf = new Float32Array(flushCount * nVerts * 3);
        let filled = 0;
        return {
          async push(posF32) {
            buf.set(posF32, filled * nVerts * 3);
            filled += 1;
            if (filled >= flushCount) {
              await fetch(`/dump/${filename}`, {
                method: "POST",
                body: new Uint8Array(buf.buffer, 0, filled * nVerts * 3 * 4),
              });
              filled = 0;
            }
          },
          async flush() {
            if (filled > 0) {
              await fetch(`/dump/${filename}`, {
                method: "POST",
                body: new Uint8Array(buf.buffer, 0, filled * nVerts * 3 * 4),
              });
              filled = 0;
            }
          },
        };
      }

      const errStats = (a, b) => {
        let maxAbs = 0, sumSq = 0, maxRef = 0;
        const n = a.length;
        for (let i = 0; i < n; i++) {
          const d = Math.abs(a[i] - b[i]);
          const ar = Math.abs(b[i]);
          if (d > maxAbs) maxAbs = d;
          if (ar > maxRef) maxRef = ar;
          sumSq += d * d;
        }
        const nv = Math.floor(n / 3);
        let sumSq3 = 0, maxV = 0;
        for (let v = 0; v < nv; v++) {
          const dx = a[v * 3] - b[v * 3];
          const dy = a[v * 3 + 1] - b[v * 3 + 1];
          const dz = a[v * 3 + 2] - b[v * 3 + 2];
          const d2 = dx * dx + dy * dy + dz * dz;
          sumSq3 += d2;
          if (Math.sqrt(d2) > maxV) maxV = Math.sqrt(d2);
        }
        return {
          maxAbs,
          globalRelErr: maxRef > 0 ? maxAbs / maxRef : maxAbs,
          rmsScalar: Math.sqrt(sumSq / n),
          rmsVec3Mm: Math.sqrt(sumSq3 / Math.max(nv, 1)) * 1000.0,
          maxVec3Mm: maxV * 1000.0,
        };
      };

      const pct = (xs) => {
        if (!xs.length) return null;
        const s = [...xs].sort((a, b) => a - b);
        const q = (p) => s[Math.min(s.length - 1, Math.floor(p * (s.length - 1) + 0.5))];
        const r = (v) => Math.round(v * 1000) / 1000;
        return { p50: r(q(0.5)), p95: r(q(0.95)), p99: r(q(0.99)), min: r(s[0]), max: r(s[s.length - 1]) };
      };

      // Check ALL 3 coordinates (no early break!) and ALL 6 room planes
      const inspectState = (pos, room) => {
        let nonFiniteCoords = 0;
        let minX = Infinity, maxX = -Infinity;
        let minY = Infinity, maxY = -Infinity;
        let minZ = Infinity, maxZ = -Infinity;
        let sumX = 0, sumY = 0;
        for (let i = 0; i < nVerts; i++) {
          const x = pos[i * 3], y = pos[i * 3 + 1], z = pos[i * 3 + 2];
          if (!Number.isFinite(x)) nonFiniteCoords += 1;
          else { if (x < minX) minX = x; if (x > maxX) maxX = x; sumX += x; }
          if (!Number.isFinite(y)) nonFiniteCoords += 1;
          else { if (y < minY) minY = y; if (y > maxY) maxY = y; sumY += y; }
          if (!Number.isFinite(z)) nonFiniteCoords += 1;
          else { if (z < minZ) minZ = z; if (z > maxZ) maxZ = z; }
        }
        const floorPenMm = Math.max(0, room.floorY - minY) * 1000.0;
        const ceilPenMm = Math.max(0, maxY - room.ceilY) * 1000.0;
        const wallXPenMm = Math.max(0, -room.roomHx - minX, maxX - room.roomHx) * 1000.0;
        const wallZPenMm = Math.max(0, -room.roomHz - minZ, maxZ - room.roomHz) * 1000.0;
        return {
          nonFiniteCoords,
          minX,
          maxX,
          minY,
          maxY,
          comX: sumX / nVerts,
          comY: sumY / nVerts,
          floorPenMm,
          wallCeilPenMm: Math.max(ceilPenMm, wallXPenMm, wallZPenMm),
        };
      };

      const ROOM = { floorY: ROOM_MIN[1], ceilY: ROOM_MAX[1], roomHx: ROOM_MAX[0], roomHz: ROOM_MAX[2] };

      const out = {
        adapter: adapter.info ? {
          vendor: adapter.info.vendor,
          architecture: adapter.info.architecture,
          device: adapter.info.device,
          description: adapter.info.description,
        } : {},
        hasF16: device.features.has("shader-f16"),
        hasTimestamp: device.features.has("timestamp-query"),
        nVerts,
        room: ROOM,
        precisionModes: {},
        dumpedRuns: [],
        timingRuns: [],
      };

      // ---- 1. Rungs 2, 3, 4 (contact-free FP32 reference unit tests only) ----
      const x0 = getRef("x0"), v0 = getRef("v0"), inertial = getRef("inertial"), cand0 = getRef("cand0");
      const grad0 = getRef("grad0"), histLg = getRef("hist_lg"), histLu = getRef("hist_lu"), histLs = getRef("hist_ls");
      const refNetUpd = getRef("net_update"), refNetLs = getRef("net_ls_out");
      const refSubX = getRef("substep_x_end"), refSubV = getRef("substep_v_end"), refSubLs = getRef("substep_ls_end");
      const refFrameX = getRef("frame_x_end");

      const modes = [{ name: "fp32", useF16: false }];
      if (device.features.has("shader-f16")) modes.push({ name: "fp16", useF16: true });

      for (const m of modes) {
        const solver = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
          useF16: m.useF16,
          weightsFp16Bin: w16Bin,
          enableRoom: false,
          enableSelfContact: false,
          enableDat: false,
          comoving: false,
          predictorGravity: true,
        });

        const net1 = await solver.runNetworkOnce(grad0, histLg, histLu, histLs);
        const net2 = await solver.runNetworkOnce(grad0, histLg, histLu, histLs);
        let detMaxDiff = 0;
        for (let i = 0; i < net1.update.length; i++) detMaxDiff = Math.max(detMaxDiff, Math.abs(net1.update[i] - net2.update[i]));
        const r2Upd = errStats(net1.update, refNetUpd);
        const r2LsErr = Math.max(
          Math.abs(net1.logScale[0] - refNetLs[0]),
          Math.abs(net1.logScale[1] - refNetLs[1]),
          Math.abs(net1.logScale[2] - refNetLs[2])
        );
        const gGpu = await solver.runEnergyGradOnce(cand0, inertial, x0);
        const r3Grad = errStats(gGpu, grad0);

        solver.setStateMorton(x0, v0);
        await solver.stepSubsteps(1, 10, { sync: true });
        const subState = await solver.readStateMorton();
        const r4SubX = errStats(subState.positions, refSubX);
        const r4SubV = errStats(subState.velocity, refSubV);
        const r4SubLs = Math.max(
          Math.abs(subState.logScale[0] - refSubLs[0]),
          Math.abs(subState.logScale[1] - refSubLs[1]),
          Math.abs(subState.logScale[2] - refSubLs[2])
        );

        solver.setStateMorton(x0, v0);
        await solver.stepSubsteps(5, 10, { sync: true });
        const frPos = await solver.readPositionsMorton();
        const r4FrameX = errStats(frPos, refFrameX);

        out.precisionModes[m.name] = {
          rung2_network: {
            globalRelErr: r2Upd.globalRelErr,
            maxAbsErr: r2Upd.maxAbs,
            rmsErr: r2Upd.rmsScalar,
            logScaleMaxAbsErr: r2LsErr,
            networkDeterminismMaxDiff: detMaxDiff,
          },
          rung3_energy_grad: {
            globalRelErr: r3Grad.globalRelErr,
            maxAbsErr: r3Grad.maxAbs,
          },
          rung4_substep_K10: {
            posRmsMm: r4SubX.rmsVec3Mm,
            posMaxMm: r4SubX.maxVec3Mm,
            velRms: r4SubV.rmsScalar,
            logScaleMaxAbsErr: r4SubLs,
          },
          rung4_frame_5x10: {
            posRmsMm: r4FrameX.rmsVec3Mm,
            posMaxMm: r4FrameX.maxVec3Mm,
          },
        };
        solver.destroy();
      }

      // ---- Common start states ----
      const restPos = new Float32Array(meshBin, meshMeta.arrays.rest.byteOffset, meshMeta.arrays.rest.byteLength / 4);
      const vertexMass = new Float32Array(meshBin, meshMeta.arrays.vertex_mass.byteOffset, meshMeta.arrays.vertex_mass.byteLength / 4);
      let restMinY = Infinity, restMaxY = -Infinity, restMassSum = 0, restComY = 0;
      for (let i = 0; i < nVerts; i++) {
        const y = restPos[i * 3 + 1];
        if (y < restMinY) restMinY = y;
        if (y > restMaxY) restMaxY = y;
        restComY += vertexMass[i] * y;
        restMassSum += vertexMass[i];
      }
      const restHeight = restMaxY - restMinY;
      restComY /= restMassSum;

      const makeStart = (height, vx = 0, vy = 0, vz = 0) => {
        const p = new Float32Array(nVerts * 3);
        const v = new Float32Array(nVerts * 3);
        for (let i = 0; i < nVerts; i++) {
          p[i * 3] = restPos[i * 3];
          p[i * 3 + 1] = restPos[i * 3 + 1] - restMinY + height;
          p[i * 3 + 2] = restPos[i * 3 + 2];
          v[i * 3] = vx; v[i * 3 + 1] = vy; v[i * 3 + 2] = vz;
        }
        return { p, v };
      };

      const massWeightedComYAndVy = (pos, vel) => {
        let cy = 0, vy = 0;
        for (let i = 0; i < nVerts; i++) {
          cy += vertexMass[i] * pos[i * 3 + 1];
          vy += vertexMass[i] * vel[i * 3 + 1];
        }
        return { comY: cy / restMassSum, vy: vy / restMassSum };
      };

      function makeFullSolver(opts = {}) {
        // Self-contact + DAT ALWAYS ON (no Tier A!)
        return new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
          useF16: opts.useF16 !== undefined ? Boolean(opts.useF16 && device.features.has("shader-f16")) : device.features.has("shader-f16"),
          weightsFp16Bin: w16Bin,
          dt: opts.dt ?? (1.0 / 300.0),
          frameDt: opts.frameDt ?? (1.0 / 60.0),
          gravity: opts.gravity ?? 9.81,
          enableRoom: true,
          floorY: ROOM.floorY,
          ceilY: ROOM.ceilY,
          roomHx: ROOM.roomHx,
          roomHz: ROOM.roomHz,
          enableSelfContact: true,
          enableDat: true,
          comoving: opts.comoving !== false,
          enableRigidRef: Boolean(opts.enableRigidRef),
          gpuWorkMultiplier: opts.gpuWorkMultiplier ?? 1.0,
          maxSubstepsPerSubmit: opts.maxSubstepsPerSubmit ?? 0,
          minIters: opts.minIters ?? 0,
          adaptScaleTol: opts.adaptScaleTol ?? 0.0,
          adaptGradTol: opts.adaptGradTol ?? 0.0,
          frameVelocityMode: opts.frameVelocityMode || "midrange",
          queryRadius: opts.queryRadius ?? 0.02,
          predictorDatRounds: opts.predictorDatRounds ?? 8,
          maxPairs: opts.maxPairs ?? 262144,
          autoGrowPairs: opts.autoGrowPairs !== false,
          bodyK: 10000.0,
          selfK: 1000.0,
          friction: 0.6,
        });
      }

      // ---- 2. Per-substep audited runs (drop FP16 x2, drop FP32, overflow recover, wall 6 & 10 m/s) ----
      async function runSubstepDump(label, start, solverOpts, nFrames = 60, substeps = 5, K = 10) {
        const s = makeFullSolver(solverOpts);
        s.setStateMorton(start.p, start.v);
        const initMeta = await s.forceDetect();
        const dumper = makeDumper(`${label}.f32`, 60);
        const initPos = await s.readPositionsMorton();
        await dumper.push(initPos);

        const initComY = massWeightedComYAndVy(initPos, start.v).comY;
        let totalNonFinite = 0;
        let maxFloorPenMm = 0, maxWallCeilPenMm = 0;
        let minHeightRatio = Infinity;
        let impactMinComY_mm = Infinity;
        let postImpactPeakComY_mm = -Infinity;
        let touchedFloor = false;
        let touchSubstep = -1;
        let wallTouchStart = -1;
        let wallTouchLast = -1;
        let wallReboundVx = 0;
        let prevComX = inspectState(initPos, ROOM).comX;
        let substep100 = null;
        const dt = s.config.dt;
        const g = s.config.gravity;

        const totalSubs = nFrames * substeps;
        for (let k = 1; k <= totalSubs; k++) {
          await s.stepSubsteps(1, K, { sync: true });
          const pos = await s.readPositionsMorton();
          await dumper.push(pos);
          const st = inspectState(pos, ROOM);
          const comVx = (st.comX - prevComX) / dt;
          prevComX = st.comX;
          totalNonFinite += st.nonFiniteCoords;
          if (st.floorPenMm > maxFloorPenMm) maxFloorPenMm = st.floorPenMm;
          if (st.wallCeilPenMm > maxWallCeilPenMm) maxWallCeilPenMm = st.wallCeilPenMm;
          if (st.maxX > ROOM.roomHx - 0.005) {
            if (wallTouchStart < 0) wallTouchStart = k;
            wallTouchLast = k;
          }
          if (wallTouchStart >= 0 && comVx < wallReboundVx) wallReboundVx = comVx;
          const hRatio = (st.maxY - st.minY) / restHeight;
          if (!touchedFloor && st.minY < 0.005) {
            touchedFloor = true;
            touchSubstep = k;
          }
          if (touchedFloor) {
            if (hRatio < minHeightRatio) minHeightRatio = hRatio;
            if (k <= touchSubstep + 40 && st.comY * 1000 < impactMinComY_mm) impactMinComY_mm = st.comY * 1000;
            if (k > touchSubstep + 15 && st.comY * 1000 > postImpactPeakComY_mm) postImpactPeakComY_mm = st.comY * 1000;
          }
          if (k === 100) {
            const full = await s.readStateMorton();
            const c100 = massWeightedComYAndVy(full.positions, full.velocity);
            const discreteVy = -100 * g * dt;
            const discreteComY = initComY - g * dt * dt * (100 * 101) / 2;
            substep100 = {
              comY_mm: Math.round(c100.comY * 10000) / 10,
              freeFallComY_mm: Math.round(discreteComY * 10000) / 10,
              comErrorMm: Math.round((c100.comY - discreteComY) * 10000) / 10,
              vy: Math.round(c100.vy * 10000) / 10000,
              freeFallVy: Math.round(discreteVy * 10000) / 10000,
              vyErrorPct: Math.round(((c100.vy - discreteVy) / Math.abs(discreteVy)) * 10000) / 100,
            };
          }
        }
        await dumper.flush();
        const endMeta = await s.readDatMeta();
        s.destroy();

        const summary = {
          label,
          nFrames,
          substeps,
          K,
          totalStates: totalSubs + 1,
          useF16: Boolean(solverOpts.useF16 !== false && device.features.has("shader-f16")),
          comoving: solverOpts.comoving !== false,
          nonFiniteCoords: totalNonFinite,
          maxFloorPenMm: Math.round(maxFloorPenMm * 1000) / 1000,
          maxWallCeilPenMm: Math.round(maxWallCeilPenMm * 1000) / 1000,
          minHeightRatio: Number.isFinite(minHeightRatio) ? Math.round(minHeightRatio * 1000) / 1000 : null,
          impactMinComY_mm: Number.isFinite(impactMinComY_mm) ? Math.round(impactMinComY_mm * 10) / 10 : null,
          postImpactPeakComY_mm: Number.isFinite(postImpactPeakComY_mm) ? Math.round(postImpactPeakComY_mm * 10) / 10 : null,
          wallContactMs: wallTouchStart >= 0 ? Math.round((wallTouchLast - wallTouchStart + 1) * dt * 1000 * 10) / 10 : null,
          wallReboundVx: wallTouchStart >= 0 ? Math.round(wallReboundVx * 1000) / 1000 : null,
          substep100,
          totalRefreshes: endMeta.totalRefreshes,
          refreshesPerFrame: Math.round((endMeta.totalRefreshes / nFrames) * 1000) / 1000,
          initVt: initMeta.vtCount,
          initEe: initMeta.eeCount,
          endVt: endMeta.vtCount,
          endEe: endMeta.eeCount,
          endMaxPairs: endMeta.maxPairs,
          overflowEvents: endMeta.overflowEvents,
          bufferGrowCount: endMeta.bufferGrowCount,
          overflowedAtEnd: endMeta.overflowed,
        };
        out.dumpedRuns.push(summary);
        return summary;
      }

      // Framed 5x10 GPU timing run (exact single-command-buffer per frame timing)
      async function runFramedTiming(label, start, solverOpts, nFrames = 60, substeps = 5, K = 10) {
        const s = makeFullSolver(solverOpts);
        s.setStateMorton(start.p, start.v);
        await s.forceDetect();
        const gpuMs = [], wallMs = [], perFrameRefreshes = [];
        let prevRef = 0;
        let framesOver16 = 0;
        let totalNonFinite = 0;
        for (let f = 0; f < nFrames; f++) {
          const t0 = performance.now();
          const res = await s.stepSubsteps(substeps, K, { sync: true });
          const w = performance.now() - t0;
          wallMs.push(w);
          if (res.gpuMs != null) {
            gpuMs.push(res.gpuMs);
            if (res.gpuMs > 16.0) framesOver16 += 1;
          }
          const meta = await s.readDatMeta();
          perFrameRefreshes.push(meta.totalRefreshes - prevRef);
          prevRef = meta.totalRefreshes;
          const pos = await s.readPositionsMorton();
          totalNonFinite += inspectState(pos, ROOM).nonFiniteCoords;
        }
        const endMeta = await s.readDatMeta();
        s.destroy();
        const rec = {
          label,
          nFrames,
          substeps,
          K,
          comoving: solverOpts.comoving !== false,
          frameVelocityMode: solverOpts.frameVelocityMode || "mean",
          gpuMs: pct(gpuMs),
          wallMs: pct(wallMs),
          framesOver16ms: framesOver16,
          totalRefreshes: endMeta.totalRefreshes,
          refreshesPerFrame: Math.round((endMeta.totalRefreshes / nFrames) * 1000) / 1000,
          overflowEvents: endMeta.overflowEvents,
          nonFiniteCoords: totalNonFinite,
        };
        out.timingRuns.push(rec);
        return rec;
      }

      const dropStart = makeStart(0.60, 0, 0, 0);
      const wall6Start = makeStart(0.25, 6.0, 0, 0);
      const wall10Start = makeStart(0.25, 10.0, 0, 0);

      // Drops (same 60 frames for FP16 run1, FP16 run2, and FP32!)
      await runSubstepDump("drop_fp16_sub_run1", dropStart, { useF16: true, comoving: true }, 60, 5, 10);
      await runSubstepDump("drop_fp16_sub_run2", dropStart, { useF16: true, comoving: true }, 60, 5, 10);
      await runSubstepDump("drop_fp32_sub", dropStart, { useF16: false, comoving: true }, 60, 5, 10);

      // Framed 5x10 timing comparisons (before vs after co-moving frame, mean vs midrange vs rigid pre-move)
      await runFramedTiming("drop_fp16_no_comoving_baseline", dropStart, { useF16: true, comoving: false }, 60, 5, 10);
      await runFramedTiming("drop_fp16_comoving_mean", dropStart, { useF16: true, comoving: true, frameVelocityMode: "mean" }, 60, 5, 10);
      await runFramedTiming("drop_fp16_comoving_midrange", dropStart, { useF16: true, comoving: true, frameVelocityMode: "midrange" }, 60, 5, 10);
      await runFramedTiming("drop_fp16_rigid_ref", dropStart, { useF16: true, comoving: true, enableRigidRef: true, frameVelocityMode: "midrange" }, 60, 5, 10);

      // Stretch goal: 38.9 rad/s spin test (Galilean frame vs exact single-body Kabsch rigid pre-move)
      {
        const spinStart = (() => {
          const p = new Float32Array(nVerts * 3);
          const v = new Float32Array(nVerts * 3);
          let cx = 0, cy = 0, cz = 0;
          for (let i = 0; i < nVerts; i++) {
            p[i * 3] = restPos[i * 3];
            p[i * 3 + 1] = restPos[i * 3 + 1] - restMinY + 0.55;
            p[i * 3 + 2] = restPos[i * 3 + 2];
            cx += p[i * 3]; cy += p[i * 3 + 1]; cz += p[i * 3 + 2];
          }
          cx /= nVerts; cy /= nVerts; cz /= nVerts;
          const omegaY = 38.9;
          for (let i = 0; i < nVerts; i++) {
            const rx = p[i * 3] - cx, rz = p[i * 3 + 2] - cz;
            // omega = (0, omegaY, 0) => v = omega x r = (omegaY * rz, 0, -omegaY * rx)
            v[i * 3] = omegaY * rz;
            v[i * 3 + 1] = 0;
            v[i * 3 + 2] = -omegaY * rx;
          }
          return { p, v };
        })();
        await runSubstepDump("spin_39rads_galilean_sub", spinStart, { useF16: true, gravity: 0.0, comoving: true, enableRigidRef: false }, 60, 5, 10);
        await runSubstepDump("spin_39rads_rigid_ref_sub", spinStart, { useF16: true, gravity: 0.0, comoving: true, enableRigidRef: true }, 60, 5, 10);
        await runFramedTiming("spin_39rads_galilean_timing", spinStart, { useF16: true, gravity: 0.0, comoving: true, enableRigidRef: false }, 60, 5, 10);
        await runFramedTiming("spin_39rads_rigid_ref_timing", spinStart, { useF16: true, gravity: 0.0, comoving: true, enableRigidRef: true }, 60, 5, 10);
      }

      // Per-stage 1-iteration GPU breakdown (FP16 with full self-contact + DAT)
      {
        const sProf = makeFullSolver({ useF16: true, comoving: true, frameVelocityMode: "midrange" });
        sProf.setStateMorton(dropStart.p, dropStart.v);
        await sProf.forceDetect();
        for (let f = 0; f < 5; f++) await sProf.stepSubsteps(5, 10, { sync: true });
        const acc = {};
        const nProf = 5;
        for (let i = 0; i < nProf; i++) {
          const b = await sProf.stepSubsteps(1, 10, { profileOneIter: true });
          for (const [k, v] of Object.entries(b)) acc[k] = (acc[k] || 0) + v / nProf;
        }
        for (const k of Object.keys(acc)) acc[k] = Math.round(acc[k] * 10000) / 10000;
        out.iterProfileMs = acc;
        sProf.destroy();
      }

      // ---- 3. Forced tiny-capacity overflow tests (Item 2) ----
      {
        // 3a. Freeze guarantee when autoGrowPairs = false (maxPairs = 4096)
        const sFreeze = makeFullSolver({ useF16: true, maxPairs: 4096, autoGrowPairs: false });
        sFreeze.setStateMorton(dropStart.p, dropStart.v);
        const detMeta = await sFreeze.forceDetect();
        const pBefore = await sFreeze.readPositionsMorton();
        for (let f = 0; f < 5; f++) await sFreeze.stepSubsteps(5, 10, { sync: true });
        const pAfter = await sFreeze.readPositionsMorton();
        let maxMoveMm = 0;
        for (let i = 0; i < nVerts; i++) {
          const dx = pAfter[i * 3] - pBefore[i * 3];
          const dy = pAfter[i * 3 + 1] - pBefore[i * 3 + 1];
          const dz = pAfter[i * 3 + 2] - pBefore[i * 3 + 2];
          maxMoveMm = Math.max(maxMoveMm, Math.hypot(dx, dy, dz) * 1000.0);
        }
        sFreeze.destroy();
        out.overflowFreezeTest = {
          forcedMaxPairs: 4096,
          overflowDetected: detMeta.overflowed,
          vtCount: detMeta.vtCount,
          eeCount: detMeta.eeCount,
          vtOverflow: detMeta.vtOverflow,
          eeOverflow: detMeta.eeOverflow,
          maxMoveWhileFrozenMm: Math.round(maxMoveMm * 1e6) / 1e6,
        };
      }

      // 3b. Forced tiny capacity (4096) with automatic grow + full 60-frame drop audit
      await runSubstepDump("overflow_tiny4k_recover_sub", dropStart, { useF16: true, maxPairs: 4096, autoGrowPairs: true }, 60, 5, 10);
      // 3c. Forced mid-drop overflow (90,000 fits rest 83,780, overflows at impact ~113k) + audit
      await runSubstepDump("overflow_midstep90k_sub", dropStart, { useF16: true, maxPairs: 90000, autoGrowPairs: true }, 60, 5, 10);

      // ---- 4. Wall throws at 6 m/s and 10 m/s (per-substep dumps + framed timing) ----
      await runSubstepDump("wall_6ms_sub", wall6Start, { useF16: true, comoving: true, frameVelocityMode: "midrange" }, 60, 5, 10);
      await runSubstepDump("wall_10ms_sub", wall10Start, { useF16: true, comoving: true, frameVelocityMode: "midrange" }, 60, 5, 10);
      await runFramedTiming("wall_6ms_timing", wall6Start, { useF16: true, comoving: true, frameVelocityMode: "midrange" }, 60, 5, 10);
      await runFramedTiming("wall_10ms_timing", wall10Start, { useF16: true, comoving: true, frameVelocityMode: "midrange" }, 60, 5, 10);

      // ---- 5. 20 s of scripted violent grab-and-throw play (1,200 frames = 6,000 substeps!) ----
      {
        const sPlay = makeFullSolver({ useF16: true, comoving: true, queryRadius: 0.02 });
        const backend = new WebGpuSolverBackend(sPlay, meshMeta, meshBin, 5);
        await backend.reset(0.25);
        const dumper = makeDumper("play_20s_sub.f32", 60);
        await dumper.push(await sPlay.readPositionsMorton());

        // Intercept backend.step to dump every single substep while running real Protocol v1 session!
        let playNonFinite = 0;
        let playFloorPenMm = 0, playWallCeilPenMm = 0;
        const playGpuMs = [];
        backend.step = async (substeps, iterations) => {
          let frameGpu = 0;
          let posMorton = null;
          for (let sub = 0; sub < substeps; sub++) {
            const res = await sPlay.stepSubsteps(1, iterations, { sync: true });
            if (res.gpuMs != null) frameGpu += res.gpuMs;
            posMorton = await sPlay.readPositionsMorton();
            await dumper.push(posMorton);
            const st = inspectState(posMorton, ROOM);
            playNonFinite += st.nonFiniteCoords;
            if (st.floorPenMm > playFloorPenMm) playFloorPenMm = st.floorPenMm;
            if (st.wallCeilPenMm > playWallCeilPenMm) playWallCeilPenMm = st.wallCeilPenMm;
          }
          if (!posMorton) posMorton = await sPlay.readPositionsMorton();
          playGpuMs.push(frameGpu);
          return { posMorton, gpuMs: frameGpu, datMeta: await sPlay.readDatMeta() };
        };

        const sess = new WebGpuProtocolSession(backend, { iterations: 10 });
        let seq = 1;
        const sendCmd = (payload) => sess.enqueueRaw(encodeCommand(seq++, payload));
        const sendInp = (opts) => sess.enqueueRaw(encodeInput({
          seq: seq++,
          client_ms: sess.frame * 16,
          ray_origin: opts.ro || [0, 0.45, 2.2],
          ray_dir: opts.rd || [0, -0.1, -1],
          cam_forward: [0, 0, -1],
          depth_offset: opts.depth || 0,
          buttons: opts.buttons || 0,
          modifiers: opts.modifiers || 0,
          tool: opts.tool || 0,
          view_frame: sess.frame,
          pick_vertex: opts.pickVert ?? 0xffffffff,
          pick_epoch: 1,
        }));

        // Pick surface vertices on head, arm, torso, leg from surfPartCompact
        const partVert = (pId) => {
          for (let i = 0; i < backend.surfPartCompact.length; i++) {
            if (backend.surfPartCompact[i] === pId) return i;
          }
          return 0;
        };
        const vHead = partVert(0), vTorso = partVert(1), vArm = partVert(3), vLeg = partVert(5);

        const rayToPoint = (tx, ty, tz) => {
          const ro = [0, 0.55, 2.4];
          const dx = tx - ro[0], dy = ty - ro[1], dz = tz - ro[2];
          const len = Math.hypot(dx, dy, dz);
          return { ro, rd: [dx / len, dy / len, dz / len] };
        };

        const nPlayFrames = 1200; // 20.0 seconds at 60 Hz = 6,000 substeps!
        let impactEvents = 0;
        for (let f = 0; f < nPlayFrames; f++) {
          // Scripted violent choreography
          if (f === 10) {
            // Grab head & whip hard right into +X wall
            sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vHead, ...rayToPoint(0, 0.4, 0) });
          } else if (f > 10 && f < 45) {
            const u = (f - 10) / 35;
            sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(-0.2 + 1.35 * u, 0.5 + 0.5 * Math.sin(u * Math.PI), 0) });
          } else if (f === 45) {
            sendInp({ tool: 0, buttons: 0, ...rayToPoint(1.15, 0.6, 0) }); // violent release!
          } else if (f === 120) {
            // Grab arm & whip across room into -X wall
            sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vArm, ...rayToPoint(0.5, 0.3, 0) });
          } else if (f > 120 && f < 160) {
            const u = (f - 120) / 40;
            sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(0.6 - 1.75 * u, 0.8 - 0.5 * u, -0.3 * Math.sin(u * 3)) });
          } else if (f === 160) {
            sendInp({ tool: 0, buttons: 0, ...rayToPoint(-1.15, 0.3, 0) });
          } else if (f === 210) {
            sendCmd({ cmd: "set_preset", preset: 0 }); // Jelly!
            sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vHead, ...rayToPoint(-0.5, 0.3, 0) });
          } else if (f > 210 && f < 260) {
            const u = (f - 210) / 50;
            const yT = u < 0.5 ? (0.3 + 2.2 * u) : (1.4 - 2.65 * (u - 0.5));
            sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(0.8 * Math.sin(u * 6), Math.max(0.06, Math.min(1.42, yT)), 0) });
          } else if (f === 260) {
            sendInp({ tool: 0, buttons: 0, ...rayToPoint(0, 0.08, 0) }); // floor slam!
          } else if (f === 360) {
            sendCmd({ cmd: "set_preset", preset: 2 }); // Rubber!
          } else if (f === 370 || f === 385 || f === 400 || f === 415 || f === 430) {
            // Rapid poke barrage
            const ang = (f - 370) * 0.1;
            sendInp({ tool: 1, buttons: BTN.ACT, pickVert: vTorso, ro: [Math.sin(ang), 0.4, 2.0], rd: [-0.4 * Math.sin(ang), -0.1, -0.9] });
          } else if (f === 372 || f === 387 || f === 402 || f === 417 || f === 432) {
            sendInp({ tool: 1, buttons: 0 });
          } else if (f === 460) {
            // Violent figure-8 whip across entire room
            sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vLeg, ...rayToPoint(0, 0.3, 0) });
          } else if (f > 460 && f < 560) {
            const t = (f - 460) * 0.14;
            sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(1.05 * Math.sin(t), 0.72 + 0.58 * Math.sin(2 * t), 0.45 * Math.cos(t)) });
          } else if (f === 560) {
            sendInp({ tool: 0, buttons: 0, ...rayToPoint(1.0, 0.9, 0) });
          } else if (f === 620) {
            sendCmd({ cmd: "set_gravity", mode: "flip" }); // ceiling slam!
          } else if (f === 700) {
            sendCmd({ cmd: "set_gravity", mode: "normal" }); // floor slam from ceiling!
          } else if (f === 780) {
            sendCmd({ cmd: "set_preset", preset: 3 }); // Dough!
            sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vTorso, ...rayToPoint(0, 0.3, 0) });
          } else if (f > 780 && f < 860) {
            const u = (f - 780) / 80;
            sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(-1.05 * Math.cos(u * 9), 0.5 + 0.6 * Math.sin(u * 11), -0.65 * Math.sin(u * 7)) });
          } else if (f === 860) {
            sendInp({ tool: 0, buttons: 0, ...rayToPoint(-1.0, 0.4, -0.6) });
          } else if (f === 940) {
            sendCmd({ cmd: "set_preset", preset: 1 }); // Gummy
            // Pin foot, grab head and stretch violently, then clear pins!
            sendInp({ tool: 2, buttons: BTN.ACT, pickVert: vLeg });
          } else if (f === 942) {
            sendInp({ tool: 2, buttons: 0 });
          } else if (f === 950) {
            sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vHead, ...rayToPoint(0, 0.4, 0) });
          } else if (f > 950 && f < 1010) {
            const u = (f - 950) / 60;
            sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(0.75 * u, 0.5 + 0.55 * u, 0.2 * u) });
          } else if (f === 1010) {
            sendInp({ tool: 0, buttons: 0, ...rayToPoint(0.75, 1.05, 0.2) });
            sendCmd({ cmd: "clear_pins" });
          } else if (f === 1060) {
            sendCmd({ cmd: "reset", height: 0.45 });
          } else if (f === 1090) {
            sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vHead, ...rayToPoint(0, 0.4, 0) });
          } else if (f > 1090 && f < 1140) {
            const u = (f - 1090) / 50;
            sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(1.1 * Math.sin(u * 7), 0.75 - 0.65 * Math.abs(Math.cos(u * 5)), 0) });
          } else if (f === 1140) {
            sendInp({ tool: 0, buttons: 0, ...rayToPoint(1.0, 0.2, 0) });
          }

          const frames = await sess.tick();
          const snap = frames.map((b) => protoMod.decodeServerMessage(b)).find((m) => m.type === protoMod.MSG.SNAPSHOT);
          if (snap) impactEvents += snap.events.length;
        }
        await dumper.flush();
        const endMeta = await sPlay.readDatMeta();
        sPlay.destroy();

        out.dumpedRuns.push({
          label: "play_20s_sub",
          nFrames: nPlayFrames,
          substeps: 5,
          K: 10,
          totalStates: nPlayFrames * 5 + 1,
          useF16: true,
          comoving: true,
          nonFiniteCoords: playNonFinite,
          maxFloorPenMm: Math.round(playFloorPenMm * 1000) / 1000,
          maxWallCeilPenMm: Math.round(playWallCeilPenMm * 1000) / 1000,
          totalRefreshes: endMeta.totalRefreshes,
          refreshesPerFrame: Math.round((endMeta.totalRefreshes / nPlayFrames) * 1000) / 1000,
          overflowEvents: endMeta.overflowEvents,
          bufferGrowCount: endMeta.bufferGrowCount,
          impactEventsEmitted: impactEvents,
          gpuMsSubstepSum: pct(playGpuMs),
        });
      }

      // Framed 5x10 timing of 120 frames of violent whip+slam play (single command buffer per frame!)
      {
        const sPlayT = makeFullSolver({ useF16: true, comoving: true, queryRadius: 0.02 });
        const backendT = new WebGpuSolverBackend(sPlayT, meshMeta, meshBin, 5);
        await backendT.reset(0.25);
        const sessT = new WebGpuProtocolSession(backendT, { iterations: 10 });
        const gpuMs = [];
        let seq = 1;
        const vHead = Math.max(0, backendT.surfPartCompact.indexOf(0));
        for (let f = 0; f < 120; f++) {
          if (f === 5) {
            sessT.enqueueRaw(encodeInput({
              seq: seq++, client_ms: f * 16, ray_origin: [0, 0.5, 2.2], ray_dir: [0, -0.05, -1],
              cam_forward: [0, 0, -1], depth_offset: 0, buttons: BTN.ACT, modifiers: 0, tool: 0,
              view_frame: sessT.frame, pick_vertex: vHead, pick_epoch: 1,
            }));
          } else if (f > 5 && f < 65) {
            const t = (f - 5) * 0.18;
            const tx = 1.05 * Math.sin(t), ty = 0.7 + 0.55 * Math.cos(t * 1.4), tz = 0.25 * Math.sin(t * 0.7);
            const ro = [0, 0.55, 2.4];
            const dx = tx - ro[0], dy = ty - ro[1], dz = tz - ro[2];
            const len = Math.hypot(dx, dy, dz);
            sessT.enqueueRaw(encodeInput({
              seq: seq++, client_ms: f * 16, ray_origin: ro, ray_dir: [dx / len, dy / len, dz / len],
              cam_forward: [0, 0, -1], depth_offset: 0, buttons: BTN.ACT, modifiers: 0, tool: 0,
              view_frame: sessT.frame,
            }));
          } else if (f === 65) {
            sessT.enqueueRaw(encodeInput({
              seq: seq++, client_ms: f * 16, ray_origin: [0, 0.55, 2.4], ray_dir: [0.4, 0, -0.9],
              cam_forward: [0, 0, -1], depth_offset: 0, buttons: 0, modifiers: 0, tool: 0,
              view_frame: sessT.frame,
            }));
          }
          const origStep = backendT.step.bind(backendT);
          let lastGpu = null;
          backendT.step = async (sub, K) => {
            const r = await origStep(sub, K);
            lastGpu = r.gpuMs;
            return r;
          };
          await sessT.tick();
          backendT.step = origStep;
          if (lastGpu != null) gpuMs.push(lastGpu);
        }
        const endMeta = await sPlayT.readDatMeta();
        sPlayT.destroy();
        out.timingRuns.push({
          label: "play_violent_120f_timing",
          nFrames: 120,
          substeps: 5,
          K: 10,
          comoving: true,
          gpuMs: pct(gpuMs),
          totalRefreshes: endMeta.totalRefreshes,
          refreshesPerFrame: Math.round((endMeta.totalRefreshes / 120) * 1000) / 1000,
          overflowEvents: endMeta.overflowEvents,
        });
      }

      // ---- 5b. Step 8: GPU work multiplier (2x) bit-identity & exact GPU timing ratio check ----
      {
        const s1 = makeFullSolver({ useF16: true, comoving: true, enableRigidRef: true, maxSubstepsPerSubmit: 1, gpuWorkMultiplier: 1.0 });
        const s2 = makeFullSolver({ useF16: true, comoving: true, enableRigidRef: true, maxSubstepsPerSubmit: 1, gpuWorkMultiplier: 2.0 });
        s1.setStateMorton(dropStart.p, dropStart.v);
        s2.setStateMorton(dropStart.p, dropStart.v);
        await s1.forceDetect();
        await s2.forceDetect();
        const g1 = [], g2 = [];
        for (let f = 0; f < 25; f++) {
          const r1 = await s1.stepSubsteps(5, 10, { sync: true, readPositions: true });
          const r2 = await s2.stepSubsteps(5, 10, { sync: true, readPositions: true });
          if (r1.gpuMs != null) g1.push(r1.gpuMs);
          if (r2.gpuMs != null) g2.push(r2.gpuMs);
        }
        const p1 = await s1.readPositionsMorton();
        const p2 = await s2.readPositionsMorton();
        let maxDiffMm = 0;
        for (let i = 0; i < nVerts; i++) {
          const d = Math.hypot(p1[i * 3] - p2[i * 3], p1[i * 3 + 1] - p2[i * 3 + 1], p1[i * 3 + 2] - p2[i * 3 + 2]) * 1000;
          if (d > maxDiffMm) maxDiffMm = d;
        }
        s1.destroy();
        s2.destroy();
        const p50_1 = pct(g1)?.p50 || 1;
        const p50_2 = pct(g2)?.p50 || 1;
        out.gpuWorkMultiplierCheck = {
          gpu1x_p50_ms: p50_1,
          gpu2x_p50_ms: p50_2,
          measuredRatio: Math.round((p50_2 / p50_1) * 1000) / 1000,
          physicsMaxDiffMm: maxDiffMm,
          bitIdentical: maxDiffMm === 0,
        };
      }

      // ---- 5c. Step 8: Adaptive controller unit verification ----
      {
        const ctrl = new WebGpuAdaptiveController();
        for (let i = 0; i < 6; i++) ctrl.observeTick(22.0, 21.0); // over 16.67ms -> drops from T0
        const droppedTier = ctrl.tierIndex;
        const ctrlSlow = new WebGpuAdaptiveController({ fixedTier: WEBGPU_ADAPT_TIERS.length - 1 });
        let tripped = false;
        for (let w = 0; w < 8; w++) {
          if (ctrlSlow.observePerfWindow({ elapsedSec: 1.0, realtimeRatio: 0.35, ticksPerSec: 8.0, timeScale: 1.0, pageHidden: false })) {
            tripped = true;
            break;
          }
        }
        out.adaptControllerCheck = {
          droppedFromT0: droppedTier > 0,
          droppedTier,
          tooSlowTripped: tripped,
          adapterLabelSample: formatAdapterName({ vendor: "apple", architecture: "metal-3", device: "", description: "" }),
        };
      }

      // ---- 5d. Step 8: Adapted 20 s substep-dumped runs (R2 for 1x violent, 1x idle-drop, 2x slow-GPU violent, wall 10 m/s) ----
      async function runAdaptedSubstepAudit(label, { gpuWorkMultiplier = 1.0, mode = "violent", durationSimSec = 20.0 } = {}) {
        const adapt = new WebGpuAdaptiveController();
        const initTier = adapt.currentTier;
        const s = makeFullSolver({
          useF16: true,
          comoving: true,
          enableRigidRef: true,
          maxSubstepsPerSubmit: 1,
          gpuWorkMultiplier,
          queryRadius: 0.02,
        });
        s.setConfig({ dt: initTier.dt, frameDt: 1 / initTier.tickHz });
        const backend = new WebGpuSolverBackend(s, meshMeta, meshBin, initTier.substeps);
        await backend.reset(mode === "idle_drop" ? 0.60 : 0.25);

        const dumper = makeDumper(`${label}.f32`, 60);
        await dumper.push(await s.readPositionsMorton());

        let nonFinite = 0, floorPenMm = 0, wallCeilPenMm = 0, totalSubstates = 1;
        const tickGpuMsList = [];
        const tierCounts = {};
        let totalSimulatedBudgetSec = 0;

        backend.step = async (substeps, iterations) => {
          let frameGpu = 0;
          let posMorton = null;
          let datMeta = null;
          for (let sub = 0; sub < substeps; sub++) {
            const res = await s.stepSubsteps(1, iterations, { sync: true, readPositions: true });
            if (res.gpuMs != null) frameGpu += res.gpuMs;
            posMorton = res.positions;
            datMeta = res.datMeta;
            await dumper.push(posMorton);
            totalSubstates += 1;
            const st = inspectState(posMorton, ROOM);
            nonFinite += st.nonFiniteCoords;
            if (st.floorPenMm > floorPenMm) floorPenMm = st.floorPenMm;
            if (st.wallCeilPenMm > wallCeilPenMm) wallCeilPenMm = st.wallCeilPenMm;
          }
          if (!posMorton) posMorton = await s.readPositionsMorton();
          tickGpuMsList.push(frameGpu);
          return { posMorton, gpuMs: frameGpu, datMeta: datMeta || await s.readDatMeta() };
        };

        const sess = new WebGpuProtocolSession(backend, { iterations: initTier.iterations });
        let seq = 1;
        const sendCmd = (payload) => sess.enqueueRaw(encodeCommand(seq++, payload));
        const sendInp = (opts) => sess.enqueueRaw(encodeInput({
          seq: seq++,
          client_ms: Math.round(sess.simTime * 1000),
          ray_origin: opts.ro || [0, 0.45, 2.2],
          ray_dir: opts.rd || [0, -0.1, -1],
          cam_forward: [0, 0, -1],
          depth_offset: opts.depth || 0,
          buttons: opts.buttons || 0,
          modifiers: opts.modifiers || 0,
          tool: opts.tool || 0,
          view_frame: sess.frame,
          pick_vertex: opts.pickVert ?? 0xffffffff,
          pick_epoch: 1,
        }));

        const partVert = (pId) => {
          for (let i = 0; i < backend.surfPartCompact.length; i++) {
            if (backend.surfPartCompact[i] === pId) return i;
          }
          return 0;
        };
        const vHead = partVert(0), vTorso = partVert(1), vArm = partVert(3), vLeg = partVert(5);
        const rayToPoint = (tx, ty, tz) => {
          const ro = [0, 0.55, 2.4];
          const dx = tx - ro[0], dy = ty - ro[1], dz = tz - ro[2];
          const len = Math.hypot(dx, dy, dz);
          return { ro, rd: [dx / len, dy / len, dz / len] };
        };

        let lastPhase = "";
        let nextDropAt = 5.0;
        let ticks = 0;

        while (sess.simTime < durationSimSec - 1e-6) {
          const t = sess.simTime;
          if (mode === "idle_drop") {
            if (t >= nextDropAt && t < durationSimSec - 1.0) {
              sendCmd({ cmd: "reset", height: 0.60 });
              nextDropAt += 5.0;
            }
          } else {
            // Same 20 s violent choreography indexed by physical time t (seconds)
            if (t >= 0.16 && t < 0.75) {
              const u = (t - 0.16) / 0.59;
              if (lastPhase !== "w1") {
                lastPhase = "w1";
                sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vHead, ...rayToPoint(0, 0.4, 0) });
              } else {
                sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(-0.2 + 1.35 * u, 0.5 + 0.5 * Math.sin(u * Math.PI), 0) });
              }
            } else if (t >= 0.75 && lastPhase === "w1") {
              lastPhase = "r1";
              sendInp({ tool: 0, buttons: 0, ...rayToPoint(1.15, 0.6, 0) });
            } else if (t >= 2.0 && t < 2.66) {
              const u = (t - 2.0) / 0.66;
              if (lastPhase !== "w2") {
                lastPhase = "w2";
                sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vArm, ...rayToPoint(0.5, 0.3, 0) });
              } else {
                sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(0.6 - 1.75 * u, 0.8 - 0.5 * u, -0.3 * Math.sin(u * 3)) });
              }
            } else if (t >= 2.66 && lastPhase === "w2") {
              lastPhase = "r2";
              sendInp({ tool: 0, buttons: 0, ...rayToPoint(-1.15, 0.3, 0) });
            } else if (t >= 3.5 && t < 4.33) {
              const u = (t - 3.5) / 0.83;
              if (lastPhase !== "w3") {
                lastPhase = "w3";
                sendCmd({ cmd: "set_preset", preset: 0 });
                sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vHead, ...rayToPoint(-0.5, 0.3, 0) });
              } else {
                const yT = u < 0.5 ? (0.3 + 2.2 * u) : (1.4 - 2.65 * (u - 0.5));
                sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(0.8 * Math.sin(u * 6), Math.max(0.06, Math.min(1.42, yT)), 0) });
              }
            } else if (t >= 4.33 && lastPhase === "w3") {
              lastPhase = "r3";
              sendInp({ tool: 0, buttons: 0, ...rayToPoint(0, 0.08, 0) });
            } else if (t >= 6.0 && lastPhase === "r3") {
              lastPhase = "p2";
              sendCmd({ cmd: "set_preset", preset: 2 });
            } else if (t >= 6.2 && t < 7.3 && lastPhase !== "poke_done") {
              const idx = Math.floor((t - 6.2) / 0.22);
              const tag = `pk_${idx}`;
              if (idx < 5 && lastPhase !== tag) {
                lastPhase = tag;
                const ang = idx * 0.4;
                sendInp({ tool: 1, buttons: BTN.ACT, pickVert: vTorso, ro: [Math.sin(ang), 0.4, 2.0], rd: [-0.4 * Math.sin(ang), -0.1, -0.9] });
                sendInp({ tool: 1, buttons: 0 });
              } else if (idx >= 5) {
                lastPhase = "poke_done";
              }
            } else if (t >= 7.66 && t < 9.33) {
              const u = (t - 7.66) * 8.4;
              if (lastPhase !== "f8") {
                lastPhase = "f8";
                sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vLeg, ...rayToPoint(0, 0.3, 0) });
              } else {
                sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(1.05 * Math.sin(u), 0.72 + 0.58 * Math.sin(2 * u), 0.45 * Math.cos(u)) });
              }
            } else if (t >= 9.33 && lastPhase === "f8") {
              lastPhase = "f8r";
              sendInp({ tool: 0, buttons: 0, ...rayToPoint(1.0, 0.9, 0) });
            } else if (t >= 10.33 && lastPhase === "f8r") {
              lastPhase = "gflip";
              sendCmd({ cmd: "set_gravity", mode: "flip" });
            } else if (t >= 11.66 && lastPhase === "gflip") {
              lastPhase = "gnorm";
              sendCmd({ cmd: "set_gravity", mode: "normal" });
            } else if (t >= 13.0 && t < 14.33) {
              const u = (t - 13.0) / 1.33;
              if (lastPhase !== "dough") {
                lastPhase = "dough";
                sendCmd({ cmd: "set_preset", preset: 3 });
                sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vTorso, ...rayToPoint(0, 0.3, 0) });
              } else {
                sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(-1.05 * Math.cos(u * 9), 0.5 + 0.6 * Math.sin(u * 11), -0.65 * Math.sin(u * 7)) });
              }
            } else if (t >= 14.33 && lastPhase === "dough") {
              lastPhase = "dough_r";
              sendInp({ tool: 0, buttons: 0, ...rayToPoint(-1.0, 0.4, -0.6) });
            } else if (t >= 15.66 && lastPhase === "dough_r") {
              lastPhase = "pin";
              sendCmd({ cmd: "set_preset", preset: 1 });
              sendInp({ tool: 2, buttons: BTN.ACT, pickVert: vLeg });
              sendInp({ tool: 2, buttons: 0 });
            } else if (t >= 15.85 && t < 16.85) {
              const u = (t - 15.85) / 1.0;
              if (lastPhase !== "stretch") {
                lastPhase = "stretch";
                sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vHead, ...rayToPoint(0, 0.4, 0) });
              } else {
                sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(0.75 * u, 0.5 + 0.55 * u, 0.2 * u) });
              }
            } else if (t >= 16.85 && lastPhase === "stretch") {
              lastPhase = "unpin";
              sendInp({ tool: 0, buttons: 0, ...rayToPoint(0.75, 1.05, 0.2) });
              sendCmd({ cmd: "clear_pins" });
            } else if (t >= 17.66 && lastPhase === "unpin") {
              lastPhase = "res";
              sendCmd({ cmd: "reset", height: 0.45 });
            } else if (t >= 18.16 && t < 19.0) {
              const u = (t - 18.16) / 0.84;
              if (lastPhase !== "endw") {
                lastPhase = "endw";
                sendInp({ tool: 0, buttons: BTN.ACT, pickVert: vHead, ...rayToPoint(0, 0.4, 0) });
              } else {
                sendInp({ tool: 0, buttons: BTN.ACT, ...rayToPoint(1.1 * Math.sin(u * 7), 0.75 - 0.65 * Math.abs(Math.cos(u * 5)), 0) });
              }
            } else if (t >= 19.0 && lastPhase === "endw") {
              lastPhase = "done";
              sendInp({ tool: 0, buttons: 0, ...rayToPoint(1.0, 0.2, 0) });
            }
          }

          const curTier = adapt.currentTier;
          tierCounts[curTier.name] = (tierCounts[curTier.name] || 0) + 1;
          await sess.tick();
          const lastGpu = tickGpuMsList[tickGpuMsList.length - 1] || 0;
          const resAdapt = adapt.observeTick(lastGpu + 0.7, lastGpu);
          if (resAdapt.changed) sess.setAdaptationTier(resAdapt.tier);
          totalSimulatedBudgetSec += 1 / curTier.tickHz;
          ticks += 1;
        }

        await dumper.flush();
        const endMeta = await s.readDatMeta();
        s.destroy();

        const rec = {
          label,
          mode,
          gpuWorkMultiplier,
          nFrames: ticks,
          simTimeSec: Math.round(sess.simTime * 1000) / 1000,
          totalStates: totalSubstates,
          useF16: true,
          comoving: true,
          enableRigidRef: true,
          finalTier: adapt.currentTier.id,
          finalTierName: adapt.currentTier.name,
          tierCounts,
          nonFiniteCoords: nonFinite,
          maxFloorPenMm: Math.round(floorPenMm * 1000) / 1000,
          maxWallCeilPenMm: Math.round(wallCeilPenMm * 1000) / 1000,
          totalRefreshes: endMeta.totalRefreshes,
          overflowEvents: endMeta.overflowEvents,
          bufferGrowCount: endMeta.bufferGrowCount,
          gpuMsSubstepSum: pct(tickGpuMsList),
          budgetSec: Math.round(totalSimulatedBudgetSec * 1000) / 1000,
        };
        out.dumpedRuns.push(rec);
        return rec;
      }

      const adapted1xViolent = await runAdaptedSubstepAudit("play_20s_adapted_sub", { gpuWorkMultiplier: 1.0, mode: "violent", durationSimSec: 20.0 });
      await runAdaptedSubstepAudit("idle_drop_20s_adapted_sub", { gpuWorkMultiplier: 1.0, mode: "idle_drop", durationSimSec: 20.0 });
      const adapted2xViolent = await runAdaptedSubstepAudit("play_20s_slow2x_adapted_sub", { gpuWorkMultiplier: 2.0, mode: "violent", durationSimSec: 20.0 });

      // Also audit 10 m/s wall throw at the steady adapted tiers for 1x and 2x!
      const t1x = WEBGPU_ADAPT_TIERS[adapted1xViolent.finalTier] || WEBGPU_ADAPT_TIERS[1];
      const t2x = WEBGPU_ADAPT_TIERS[adapted2xViolent.finalTier] || WEBGPU_ADAPT_TIERS[WEBGPU_ADAPT_TIERS.length - 1];
      await runSubstepDump("wall_10ms_adapted_1x_sub", wall10Start, {
        useF16: true, comoving: true, enableRigidRef: true, dt: t1x.dt, frameDt: 1 / t1x.tickHz,
        minIters: t1x.minIters ?? 0, adaptScaleTol: t1x.adaptScaleTol ?? 0.0, adaptGradTol: t1x.adaptGradTol ?? 0.0,
      }, t1x.tickHz, t1x.substeps, t1x.iterations);
      await runSubstepDump("wall_10ms_adapted_2x_sub", wall10Start, {
        useF16: true, comoving: true, enableRigidRef: true, dt: t2x.dt, frameDt: 1 / t2x.tickHz,
        minIters: t2x.minIters ?? 0, adaptScaleTol: t2x.adaptScaleTol ?? 0.0, adaptGradTol: t2x.adaptGradTol ?? 0.0,
      }, t2x.tickHz, t2x.substeps, t2x.iterations);

      out.gpuErrors = gpuErrors;
      device.destroy();
      return out;
    });

    // ---- 6. Playable dist/preview/webgpu.html E2E checks (Item 6) ----
    report.playablePageE2E = {};

    // 6a. Default webgpu.html (FP16 WebGPU in Web Worker)
    {
      const p1 = await ctx.newPage();
      const pageErrors = [];
      p1.on("pageerror", (e) => pageErrors.push(e.message));
      await p1.goto(`${baseUrl}/preview/webgpu.html`);
      await p1.waitForFunction(() => window.__squishy?.connectionState === "ready", null, { timeout: 25000 });
      await p1.waitForFunction(() => (window.__squishy?.currentFrame || 0) >= 15, null, { timeout: 15000 });
      const bannerText = (await p1.locator("#webgpu-experimental-banner").textContent()).trim();
      const metricsBefore = await p1.evaluate(() => ({
        hello: window.__squishy.hello,
        metrics: window.__squishy.getMetrics(),
        feel: window.__squishy.getFeelState(),
        webgpu: window.__squishyWebGpu,
        consoleErrors: window.__squishy.consoleErrors,
      }));
      // Test real interactive commands via existing client UI / window.__squishy
      await p1.evaluate(async () => {
        await window.__squishy.sendCommand({ cmd: "set_preset", preset: 0 });
        await window.__squishy.sendCommand({ cmd: "reset" });
      });
      // Test real pointer grab + drag + release on canvas
      await p1.mouse.move(512, 360);
      await p1.mouse.down();
      await p1.mouse.move(680, 260, { steps: 6 });
      await p1.mouse.up();
      await p1.waitForTimeout(300);
      const metricsAfter = await p1.evaluate(() => ({
        currentFrame: window.__squishy.currentFrame,
        bodies: window.__squishy.getMetrics().bodies,
        consoleErrors: window.__squishy.consoleErrors,
      }));
      report.playablePageE2E.fp16Worker = {
        bannerText,
        bannerExact: bannerText.replace(/\s+/g, " ").trim().startsWith("Experimental: the neural solver in your browser (WebGPU). Not the gate-checked build."),
        backend: metricsBefore.hello?.backend,
        nVerts: metricsBefore.metrics.nVerts,
        nTris: metricsBefore.metrics.nTris,
        cameraShakeOff: metricsBefore.feel?.settings?.cameraShake === false,
        framesReached: metricsAfter.currentFrame,
        presetAfterSwitch: metricsAfter.bodies?.[0]?.preset,
        consoleErrors: metricsAfter.consoleErrors,
        pageErrors,
      };
      await p1.close();
    }

    // 6b. FP32 fallback test (?f16=0 simulates missing shader-f16)
    {
      const p2 = await ctx.newPage();
      const pageErrors = [];
      p2.on("pageerror", (e) => pageErrors.push(e.message));
      await p2.goto(`${baseUrl}/preview/webgpu.html?f16=0`);
      await p2.waitForFunction(() => window.__squishy?.connectionState === "ready", null, { timeout: 25000 });
      await p2.waitForFunction(() => (window.__squishy?.currentFrame || 0) >= 8, null, { timeout: 15000 });
      const info = await p2.evaluate(() => ({
        backend: window.__squishy.hello?.backend,
        currentFrame: window.__squishy.currentFrame,
        consoleErrors: window.__squishy.consoleErrors,
      }));
      report.playablePageE2E.fp32Fallback = { ...info, pageErrors };
      await p2.close();
    }

    // 6c. Missing WebGPU fallback test (navigator.gpu undefined -> kind message + link to ./index.html)
    {
      const p3 = await ctx.newPage();
      await p3.addInitScript(() => {
        Object.defineProperty(navigator, "gpu", { value: undefined, configurable: true });
      });
      await p3.goto(`${baseUrl}/preview/webgpu.html`);
      await p3.waitForFunction(() => window.__squishyWebGpu?.fallbackShown === true, null, { timeout: 10000 });
      const fb = await p3.evaluate(() => {
        const el = document.getElementById("webgpu-fallback");
        const detail = document.getElementById("webgpu-fallback-detail")?.textContent?.trim() || "";
        const link = document.getElementById("webgpu-fallback-link")?.getAttribute("href") || "";
        return {
          visible: el ? !el.classList.contains("hidden") : false,
          detail,
          linkHref: link,
        };
      });
      report.playablePageE2E.noWebGpuFallback = fb;
      await p3.close();
    }

    fs.writeFileSync(OUT_FILE, JSON.stringify(report, null, 2));
    console.log("WEBGPU RUNG 7 VERIFY SUMMARY:");
    console.log("adapter:", JSON.stringify(report.adapter), "hasF16:", report.hasF16, "gpuErrors:", report.gpuErrors);
    for (const tr of report.timingRuns) {
      console.log("  TIMING", tr.label, "gpuMs:", JSON.stringify(tr.gpuMs), "refreshes:", tr.totalRefreshes, `(${tr.refreshesPerFrame}/fr)`, "ovf:", tr.overflowEvents);
    }
    for (const dr of report.dumpedRuns) {
      console.log("  DUMP", dr.label, "states:", dr.totalStates, "nonFinite:", dr.nonFiniteCoords,
        "floorPenMm:", dr.maxFloorPenMm, "wallCeilPenMm:", dr.maxWallCeilPenMm,
        "refreshes:", dr.totalRefreshes, "ovf:", dr.overflowEvents, "sub100:", JSON.stringify(dr.substep100));
    }
    console.log("  OVERFLOW_FREEZE:", JSON.stringify(report.overflowFreezeTest));
    console.log("  PLAYABLE_E2E:", JSON.stringify(report.playablePageE2E));
    if (report.gpuErrors.length > 0) process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    srv.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
