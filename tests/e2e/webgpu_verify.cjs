// End-to-end WebGPU NeDO verification and benchmark harness (Rungs 2, 3, 4, 5, 6).
// Runs in headless Chromium on real GPU (Metal on Mac) against PyTorch CPU reference vectors.
//
// Usage:
//   node tests/e2e/webgpu_verify.cjs --bundle out/bundle --out out/webgpu_verify.json
"use strict";

const { chromium } = require("playwright");
const http = require("http");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}

const BUNDLE_DIR = path.resolve(arg("--bundle", "out/bundle"));
const OUT_FILE = path.resolve(arg("--out", "out/webgpu_verify.json"));
const REPO_ROOT = process.cwd();

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".bin": "application/octet-stream",
};

function startStaticServer() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const urlPath = (req.url || "/").split("?")[0];
      if (urlPath === "/") {
        res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
        res.end(`<!doctype html><html><body>
          <canvas id="c" width="640" height="480"></canvas>
          <script type="module">
            import * as solverMod from "/client/src/webgpu/solver.js";
            window.__webgpuSolverMod = solverMod;
          </script>
        </body></html>`);
        return;
      }
      let filePath = null;
      if (urlPath.startsWith("/bundle/")) {
        filePath = path.join(BUNDLE_DIR, path.basename(urlPath));
      } else if (urlPath.startsWith("/client/src/webgpu/")) {
        filePath = path.join(REPO_ROOT, "client", "src", "webgpu", path.basename(urlPath));
      } else if (urlPath.startsWith("/client/src/")) {
        filePath = path.join(REPO_ROOT, "client", "src", path.basename(urlPath));
      }
      if (!filePath || !fs.existsSync(filePath)) {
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
      resolve({ srv, url: `http://127.0.0.1:${addr.port}/` });
    });
  });
}

(async () => {
  const { srv, url } = await startStaticServer();
  let browser;
  try {
    const args = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"];
    browser = await chromium.launch({ headless: true, args });
    const ctx = await browser.newContext({ viewport: { width: 640, height: 480 } });
    const page = await ctx.newPage();
    page.on("console", (m) => {
      if (m.type() === "error" || m.type() === "warning") console.log("[browser]", m.type(), m.text());
    });
    page.on("pageerror", (e) => console.log("[pageerror]", e.message));
    await page.goto(url);
    await page.waitForFunction(() => Boolean(window.__webgpuSolverMod), null, { timeout: 15000 });

    const report = await page.evaluate(async () => {
      const { WebGpuNedoSolver } = window.__webgpuSolverMod;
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

      const getRef = (name) => {
        const info = refMeta.arrays[name];
        return new Float32Array(refBin, info.byteOffset, info.byteLength / 4);
      };

      const errStats = (a, b) => {
        let maxAbs = 0, sumSq = 0, maxRef = 0;
        let maxRel = 0;
        const n = a.length;
        for (let i = 0; i < n; i++) {
          const d = Math.abs(a[i] - b[i]);
          const ar = Math.abs(b[i]);
          if (d > maxAbs) maxAbs = d;
          if (ar > maxRef) maxRef = ar;
          sumSq += d * d;
        }
        const nVerts = Math.floor(n / 3);
        let sumSq3 = 0, maxV = 0;
        for (let v = 0; v < nVerts; v++) {
          const dx = a[v * 3] - b[v * 3];
          const dy = a[v * 3 + 1] - b[v * 3 + 1];
          const dz = a[v * 3 + 2] - b[v * 3 + 2];
          const d2 = dx * dx + dy * dy + dz * dz;
          sumSq3 += d2;
          if (Math.sqrt(d2) > maxV) maxV = Math.sqrt(d2);
        }
        maxRel = maxRef > 0 ? maxAbs / maxRef : maxAbs;
        return {
          maxAbs,
          maxRel,
          rmsScalar: Math.sqrt(sumSq / n),
          rmsVec3Mm: Math.sqrt(sumSq3 / Math.max(nVerts, 1)) * 1000.0,
          maxVec3Mm: maxV * 1000.0,
        };
      };

      const pct = (xs) => {
        const s = [...xs].sort((a, b) => a - b);
        const q = (p) => s[Math.min(s.length - 1, Math.floor(p * (s.length - 1) + 0.5))];
        const r = (v) => Math.round(v * 1000) / 1000;
        return { p50: r(q(0.5)), p95: r(q(0.95)), p99: r(q(0.99)), min: r(s[0]), max: r(s[s.length - 1]) };
      };

      const x0 = getRef("x0");
      const v0 = getRef("v0");
      const inertial = getRef("inertial");
      const cand0 = getRef("cand0");
      const grad0 = getRef("grad0");
      const histLg = getRef("hist_lg");
      const histLu = getRef("hist_lu");
      const histLs = getRef("hist_ls");
      const refNetUpd = getRef("net_update");
      const refNetLs = getRef("net_ls_out");
      const refSubX = getRef("substep_x_end");
      const refSubV = getRef("substep_v_end");
      const refSubLs = getRef("substep_ls_end");
      const refFrameX = getRef("frame_x_end");

      const out = {
        adapter: adapter.info ? {
          vendor: adapter.info.vendor,
          architecture: adapter.info.architecture,
          device: adapter.info.device,
          description: adapter.info.description,
        } : {},
        hasF16: device.features.has("shader-f16"),
        hasTimestamp: device.features.has("timestamp-query"),
        weightsBytes: { fp32: w32Bin.byteLength, fp16: w16Bin.byteLength },
        meshBytes: meshBin.byteLength,
        precisionModes: {},
      };

      // ---- Run Rungs 2, 3, 4 for both FP32 and FP16 weights ----
      const modes = [{ name: "fp32", useF16: false }];
      if (device.features.has("shader-f16")) modes.push({ name: "fp16", useF16: true });

      for (const m of modes) {
        const solver = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
          useF16: m.useF16,
          weightsFp16Bin: w16Bin,
          enableRoom: false,
          enableSelfContact: false,
          enableDat: false,
          predictorGravity: true,
        });

        // Rung 2: Network forward + bit-determinism check
        const net1 = await solver.runNetworkOnce(grad0, histLg, histLu, histLs);
        const net2 = await solver.runNetworkOnce(grad0, histLg, histLu, histLs);
        let detMaxDiff = 0;
        for (let i = 0; i < net1.update.length; i++) {
          detMaxDiff = Math.max(detMaxDiff, Math.abs(net1.update[i] - net2.update[i]));
        }
        const r2Upd = errStats(net1.update, refNetUpd);
        const r2LsErr = Math.max(
          Math.abs(net1.logScale[0] - refNetLs[0]),
          Math.abs(net1.logScale[1] - refNetLs[1]),
          Math.abs(net1.logScale[2] - refNetLs[2])
        );

        // Rung 3: Energy gradient
        const gGpu = await solver.runEnergyGradOnce(cand0, inertial, x0);
        const r3Grad = errStats(gGpu, grad0);

        // Rung 4a: 1 contact-free substep (K=10)
        solver.setStateMorton(x0, v0);
        const tSub0 = performance.now();
        const subTime = await solver.stepSubsteps(1, 10, { sync: true });
        const subWallMs = performance.now() - tSub0;
        const subState = await solver.readStateMorton();
        const r4SubX = errStats(subState.positions, refSubX);
        const r4SubV = errStats(subState.velocity, refSubV);
        const r4SubLs = Math.max(
          Math.abs(subState.logScale[0] - refSubLs[0]),
          Math.abs(subState.logScale[1] - refSubLs[1]),
          Math.abs(subState.logScale[2] - refSubLs[2])
        );

        // Rung 4b: 1 full contact-free frame (5 substeps x K=10 = 50 iters)
        solver.setStateMorton(x0, v0);
        await solver.stepSubsteps(5, 10, { sync: true });
        const frPos = await solver.readPositionsMorton();
        const r4FrameX = errStats(frPos, refFrameX);

        // Stage-level GPU timestamp profile of 1 iteration
        solver.setStateMorton(x0, v0);
        await solver.stepSubsteps(1, 2, { sync: true }); // warm
        const stageProfile = await solver.stepSubsteps(1, 1, { profileOneIter: true });

        // Benchmark contact-free frame timing (10 warmup + 40 timed frames)
        solver.setStateMorton(x0, v0);
        for (let w = 0; w < 10; w++) await solver.stepSubsteps(5, 10, { sync: true });
        const wallFrames = [], gpuFrames = [];
        const wallSub1 = [], gpuSub1 = [];
        for (let f = 0; f < 25; f++) {
          solver.setStateMorton(x0, v0);
          const t0 = performance.now();
          const res = await solver.stepSubsteps(1, 10, { sync: true });
          wallSub1.push(performance.now() - t0);
          if (res.gpuMs != null) gpuSub1.push(res.gpuMs);
        }
        for (let f = 0; f < 40; f++) {
          solver.setStateMorton(x0, v0);
          const t0 = performance.now();
          const res = await solver.stepSubsteps(5, 10, { sync: true });
          wallFrames.push(performance.now() - t0);
          if (res.gpuMs != null) gpuFrames.push(res.gpuMs);
        }

        // Also time web-tier K=8 x 5 substeps (40 iters) and K=8 x 3 substeps (24 iters)
        const gpu40 = [], wall40 = [], gpu24 = [], wall24 = [];
        for (let f = 0; f < 30; f++) {
          solver.setStateMorton(x0, v0);
          const t0 = performance.now();
          const r = await solver.stepSubsteps(5, 8, { sync: true });
          wall40.push(performance.now() - t0);
          if (r.gpuMs != null) gpu40.push(r.gpuMs);
        }
        for (let f = 0; f < 30; f++) {
          solver.setStateMorton(x0, v0);
          const t0 = performance.now();
          const r = await solver.stepSubsteps(3, 8, { sync: true });
          wall24.push(performance.now() - t0);
          if (r.gpuMs != null) gpu24.push(r.gpuMs);
        }

        out.precisionModes[m.name] = {
          rung2_network: {
            maxRelErr: r2Upd.maxRel,
            maxAbsErr: r2Upd.maxAbs,
            rmsErr: r2Upd.rmsScalar,
            logScaleMaxAbsErr: r2LsErr,
            determinismMaxDiff: detMaxDiff,
          },
          rung3_energy_grad: {
            maxRelErr: r3Grad.maxRel,
            maxAbsErr: r3Grad.maxAbs,
            rmsErr: r3Grad.rmsScalar,
          },
          rung4_substep_K10: {
            posRmsMm: r4SubX.rmsVec3Mm,
            posMaxMm: r4SubX.maxVec3Mm,
            velRms: r4SubV.rmsScalar,
            logScaleMaxAbsErr: r4SubLs,
            substepWallMs: pct(wallSub1),
            substepGpuMs: gpuSub1.length ? pct(gpuSub1) : null,
          },
          rung4_frame_5x10: {
            posRmsMm: r4FrameX.rmsVec3Mm,
            posMaxMm: r4FrameX.maxVec3Mm,
            wallMs: pct(wallFrames),
            gpuMs: gpuFrames.length ? pct(gpuFrames) : null,
          },
          webTier_5x8_wallMs: pct(wall40),
          webTier_5x8_gpuMs: gpu40.length ? pct(gpu40) : null,
          webTier_3x8_wallMs: pct(wall24),
          webTier_3x8_gpuMs: gpu24.length ? pct(gpu24) : null,
          stageProfileOneIterMs: stageProfile,
        };
        solver.destroy();
      }

      // ---- Rung 5 & 6: Contact Detector, DAT, and 1-Second Boop Drop onto Floor ----
      const restPos = new Float32Array(meshBin, meshMeta.arrays.rest.byteOffset, meshMeta.arrays.rest.byteLength / 4);
      let restMinY = Infinity, restMaxY = -Infinity;
      for (let i = 0; i < meshMeta.n_verts; i++) {
        restMinY = Math.min(restMinY, restPos[i * 3 + 1]);
        restMaxY = Math.max(restMaxY, restPos[i * 3 + 1]);
      }
      const restHeight = restMaxY - restMinY;

      // Drop Boop from 0.60 m above floor (y = 0)
      const dropStart = new Float32Array(restPos.length);
      const zeroVel = new Float32Array(restPos.length);
      for (let i = 0; i < meshMeta.n_verts; i++) {
        dropStart[i * 3] = restPos[i * 3];
        dropStart[i * 3 + 1] = restPos[i * 3 + 1] - restMinY + 0.60;
        dropStart[i * 3 + 2] = restPos[i * 3 + 2];
      }

      async function runDropTest(label, opts, nFrames = 60, substeps = 5, K = 10) {
        const solver = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
          useF16: Boolean(opts.useF16 && device.features.has("shader-f16")),
          weightsFp16Bin: w16Bin,
          enableRoom: true,
          floorY: 0.0,
          ceilY: 2.0,
          roomHx: 1.4,
          roomHz: 1.0,
          enableSelfContact: Boolean(opts.enableSelfContact),
          enableDat: Boolean(opts.enableDat),
          queryRadius: opts.queryRadius ?? 0.02,
          predictorDatRounds: opts.predictorDatRounds ?? 2,
          bodyK: 10000.0,
          selfK: 1000.0,
          friction: 0.6,
        });
        solver.setStateMorton(dropStart, zeroVel);

        let initialDetect = null;
        if (opts.enableSelfContact || opts.enableDat) {
          const td0 = performance.now();
          initialDetect = await solver.forceDetect();
          initialDetect.wallMs = Math.round((performance.now() - td0) * 1000) / 1000;
        }

        const wallMs = [], gpuMs = [];
        let worstMinY = Infinity;
        let minHeightRatio = Infinity;
        let bounceMaxComY = -Infinity;
        let touchedFloor = false;
        let anyNaN = false;
        const trace = [];

        for (let f = 0; f < nFrames; f++) {
          const t0 = performance.now();
          const res = await solver.stepSubsteps(substeps, K, { sync: true });
          const dtWall = performance.now() - t0;
          wallMs.push(dtWall);
          if (res.gpuMs != null) gpuMs.push(res.gpuMs);

          const pos = await solver.readPositionsMorton();
          let minY = Infinity, maxY = -Infinity, sumY = 0;
          for (let i = 0; i < meshMeta.n_verts; i++) {
            const y = pos[i * 3 + 1];
            if (!Number.isFinite(y)) { anyNaN = true; break; }
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
            sumY += y;
          }
          const comY = sumY / meshMeta.n_verts;
          const hRatio = (maxY - minY) / restHeight;
          if (minY < worstMinY) worstMinY = minY;
          if (minY < 0.005) touchedFloor = true;
          if (touchedFloor && hRatio < minHeightRatio) minHeightRatio = hRatio;
          if (touchedFloor && comY > bounceMaxComY && f > 25) bounceMaxComY = comY;
          if (f % 10 === 0 || f === 20 || f === 22 || f === 24 || f === 26 || f === nFrames - 1) {
            trace.push({
              frame: f,
              minY_mm: Math.round(minY * 10000) / 10,
              comY_mm: Math.round(comY * 10000) / 10,
              heightRatio: Math.round(hRatio * 1000) / 1000,
            });
          }
        }
        const datEnd = (opts.enableSelfContact || opts.enableDat) ? await solver.readDatMeta() : null;
        solver.destroy();
        return {
          label,
          substeps,
          K,
          nFrames,
          anyNaN,
          touchedFloor,
          maxFloorPenetrationMm: Math.round(Math.max(0, -worstMinY) * 1000) / 1000,
          minY_mm: Math.round(worstMinY * 1000) / 1000,
          minSquashHeightRatio: Math.round(minHeightRatio * 1000) / 1000,
          postImpactPeakComY_mm: Number.isFinite(bounceMaxComY) ? Math.round(bounceMaxComY * 1000) / 1000 : null,
          wallMs: pct(wallMs),
          gpuMs: gpuMs.length ? pct(gpuMs) : null,
          initialDetect,
          datEnd,
          trace,
        };
      }

      out.rung5_6_drops = [];
      out.rung5_6_drops.push(await runDropTest("tier_a_room_only_fp16_5x10", { useF16: true, enableSelfContact: false, enableDat: false }, 60, 5, 10));
      out.rung5_6_drops.push(await runDropTest("tier_b_full_contact_dat_rq20_fp16_5x10", { useF16: true, enableSelfContact: true, enableDat: true, queryRadius: 0.02, predictorDatRounds: 2 }, 60, 5, 10));
      out.rung5_6_drops.push(await runDropTest("tier_b_full_contact_dat_rq12_fp16_5x10", { useF16: true, enableSelfContact: true, enableDat: true, queryRadius: 0.012, predictorDatRounds: 2 }, 60, 5, 10));
      out.rung5_6_drops.push(await runDropTest("tier_b_full_contact_dat_rq12_fp16_5x8", { useF16: true, enableSelfContact: true, enableDat: true, queryRadius: 0.012, predictorDatRounds: 2 }, 60, 5, 8));
      out.rung5_6_drops.push(await runDropTest("tier_a_room_only_fp32_5x10", { useF16: false, enableSelfContact: false, enableDat: false }, 40, 5, 10));

      // ---- Rung 6b: Live WebGL2 rendering + WebGPU compute drop in the tab + Protocol v1 check ----
      {
        const protoMod = await import("/client/src/protocol.js");
        const hubMod = await import("/client/src/webgpu/webgpu_hub.js");
        const locMod = await import("/client/src/local_socket.js");

        // Verify WebGpuPort -> LocalHub -> LocalSocket -> protocol.decodeServerMessage!
        const port = new hubMod.WebGpuPort({
          bundleBaseUrl: "/bundle/",
          substeps: 5,
          iterations: 10,
          enableDat: true,
          queryRadius: 0.012,
        });
        const hub = new locMod.LocalHub(port);
        const sock = hub.open("local://webgpu");
        const receivedTypes = [];
        let firstSnapVerts = 0;
        let lastPosOrig = null;
        let facesOrig = null;
        await new Promise((resolve, reject) => {
          const timer = setTimeout(() => reject(new Error("WebGpuPort handshake timeout")), 15000);
          sock.onmessage = (ev) => {
            const msg = protoMod.decodeServerMessage(ev.data);
            receivedTypes.push(msg.type);
            if (msg.type === protoMod.MSG.TOPOLOGY) facesOrig = msg.tri;
            if (msg.type === protoMod.MSG.SNAPSHOT) {
              firstSnapVerts = msg.n_verts;
              lastPosOrig = msg.pos;
              if (msg.frame >= 5) {
                clearTimeout(timer);
                sock.close();
                resolve();
              }
            }
          };
        });

        // Render Boop's 3,052 triangles in WebGL2 alongside 60 frames of WebGPU compute
        const canvas = document.getElementById("c");
        const gl = canvas.getContext("webgl2");
        let glRenderedFrames = 0;
        let combinedWallMs = [];
        if (gl && facesOrig) {
          const vs = gl.createShader(gl.VERTEX_SHADER);
          gl.shaderSource(vs, `#version 300 es
            in vec3 aPos;
            out vec3 vPos;
            void main() {
              vPos = aPos;
              vec3 p = aPos - vec3(0.0, 0.35, 0.0);
              float z = p.z - 1.4;
              gl_Position = vec4(p.x * 1.6 / (-z), p.y * 2.1 / (-z), (-z - 0.1) / 10.0, 1.0);
            }`);
          gl.compileShader(vs);
          const fs = gl.createShader(gl.FRAGMENT_SHADER);
          gl.shaderSource(fs, `#version 300 es
            precision mediump float;
            in vec3 vPos;
            out vec4 oCol;
            void main() {
              vec3 n = normalize(cross(dFdx(vPos), dFdy(vPos)));
              float l = max(dot(n, normalize(vec3(0.4, 0.8, 0.5))), 0.15);
              oCol = vec4(vec3(0.95, 0.45, 0.65) * l, 1.0);
            }`);
          gl.compileShader(fs);
          const prog = gl.createProgram();
          gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
          gl.useProgram(prog);
          const posBuf = gl.createBuffer();
          const idxBuf = gl.createBuffer();
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, idxBuf);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, facesOrig, gl.STATIC_DRAW);
          const loc = gl.getAttribLocation(prog, "aPos");
          gl.enable(gl.DEPTH_TEST);

          const tabSolver = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
            useF16: device.features.has("shader-f16"),
            weightsFp16Bin: w16Bin,
            enableRoom: true,
            enableSelfContact: true,
            enableDat: true,
            queryRadius: 0.012,
            predictorDatRounds: 2,
          });
          tabSolver.setStateMorton(dropStart, zeroVel);
          await tabSolver.forceDetect();
          for (let f = 0; f < 60; f++) {
            const t0 = performance.now();
            await tabSolver.stepSubsteps(5, 10, { sync: true });
            const posOrig = await tabSolver.readPositionsOriginal();
            gl.viewport(0, 0, canvas.width, canvas.height);
            gl.clearColor(0.12, 0.14, 0.18, 1.0);
            gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
            gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
            gl.bufferData(gl.ARRAY_BUFFER, posOrig, gl.DYNAMIC_DRAW);
            gl.enableVertexAttribArray(loc);
            gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0);
            gl.drawElements(gl.TRIANGLES, facesOrig.length, gl.UNSIGNED_INT, 0);
            gl.finish();
            combinedWallMs.push(performance.now() - t0);
            glRenderedFrames++;
          }
          tabSolver.destroy();
        }
        out.rung6_live_tab = {
          protocolHandshakeOk: receivedTypes.includes(protoMod.MSG.HELLO)
            && receivedTypes.includes(protoMod.MSG.TOPOLOGY)
            && receivedTypes.includes(protoMod.MSG.SNAPSHOT),
          firstSnapVerts,
          glRenderedFrames,
          combinedComputePlusWebGL2Ms: combinedWallMs.length ? pct(combinedWallMs) : null,
        };
      }

      out.gpuErrors = gpuErrors;
      device.destroy();
      return out;
    });

    fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true });
    fs.writeFileSync(OUT_FILE, JSON.stringify(report, null, 2));
    console.log("WEBGPU VERIFY SUMMARY:");
    console.log("adapter:", JSON.stringify(report.adapter), "hasF16:", report.hasF16, "hasTimestamp:", report.hasTimestamp);
    console.log("gpuErrors:", report.gpuErrors);
    for (const [mode, d] of Object.entries(report.precisionModes)) {
      console.log(`=== MODE ${mode} ===`);
      console.log("  R2 network:", JSON.stringify(d.rung2_network));
      console.log("  R3 energy_grad:", JSON.stringify(d.rung3_energy_grad));
      console.log("  R4 substep K=10:", JSON.stringify(d.rung4_substep_K10));
      console.log("  R4 frame 5x10:", JSON.stringify(d.rung4_frame_5x10));
      console.log("  stageProfileOneIterMs:", JSON.stringify(d.stageProfileOneIterMs));
    }
    for (const dr of report.rung5_6_drops) {
      console.log(`=== DROP ${dr.label} ===`);
      console.log("  anyNaN:", dr.anyNaN, "penMm:", dr.maxFloorPenetrationMm, "minH:", dr.minSquashHeightRatio,
        "wallMs:", JSON.stringify(dr.wallMs), "gpuMs:", JSON.stringify(dr.gpuMs),
        "initDet:", JSON.stringify(dr.initialDetect), "datEnd:", JSON.stringify(dr.datEnd));
    }
    console.log("=== RUNG 6 LIVE TAB + PROTOCOL V1 ===");
    console.log(" ", JSON.stringify(report.rung6_live_tab));
    if (report.gpuErrors.length > 0) process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    srv.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
