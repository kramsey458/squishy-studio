// SPDX-License-Identifier: Apache-2.0
// WebGPU Range benchmark & verification suite:
//   --phase hitch : Before vs After impact hitch at 20, 40, and 64 m/s (60 Hz desktop GPU budget)
//                   plus 50 m/s T5 continuity check. Verifies converged unclamped force,
//                   smooth impact slow-motion ramp in/out, and zero camera movement.
//   --phase sec6  : Section 6 measures on the real WebGPU solver:
//                   (a) 50 ms per-part crush (J/kg) from solver tet energies (verified vs CPU)
//                   (b) 33 ms held limb bone stretch ratio
//                   (c) Real moving-surface launches (1.80 m Sling vs 0.30 m Spring Cannon)
//                   (d) Kinematic box barrier impulse break + punch-through (vertical & horizontal)
//                   (e) All six stages' key hits + material skip test for real-solver calibration.
//   --phase all   : Run hitch + sec6.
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
const OUT_FILE = path.resolve(arg("--out", "out/range_stage_bench.json"));
const DUMP_DIR = path.resolve(arg("--dump-dir", "out/range_stage_dumps"));
const PHASE = arg("--phase", "all");
const REPO_ROOT = process.cwd();

fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true });
fs.mkdirSync(DUMP_DIR, { recursive: true });

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".bin": "application/octet-stream",
};

function startServer() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const urlPath = (req.url || "/").split("?")[0];
      if (req.method === "POST" && urlPath.startsWith("/dump/")) {
        const fname = path.basename(urlPath);
        if (!fname.endsWith(".f32")) { res.writeHead(400); res.end("bad"); return; }
        const chunks = [];
        req.on("data", (c) => chunks.push(c));
        req.on("end", () => {
          fs.appendFileSync(path.join(DUMP_DIR, fname), Buffer.concat(chunks));
          res.writeHead(200); res.end("ok");
        });
        return;
      }
      if (req.method === "POST" && urlPath.startsWith("/clear_dump/")) {
        const fname = path.basename(urlPath);
        const fp = path.join(DUMP_DIR, fname);
        if (fs.existsSync(fp)) fs.unlinkSync(fp);
        res.writeHead(200); res.end("ok");
        return;
      }
      if (urlPath === "/") {
        res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
        res.end(`<!doctype html><html><body>
          <script type="module">
            import * as solverMod from "/client/src/webgpu/solver.js";
            import * as hubMod from "/client/src/webgpu/webgpu_hub.js";
            import * as rangeMod from "/client/src/webgpu/range_measures.js";
            window.__mods = { solverMod, hubMod, rangeMod };
          </script>
        </body></html>`);
        return;
      }
      let filePath = null;
      if (urlPath.startsWith("/bundle/")) filePath = path.join(BUNDLE_DIR, path.basename(urlPath));
      else if (urlPath.startsWith("/client/src/webgpu/")) filePath = path.join(REPO_ROOT, "client", "src", "webgpu", path.basename(urlPath));
      else if (urlPath.startsWith("/client/src/")) filePath = path.join(REPO_ROOT, "client", "src", path.basename(urlPath));
      if (!filePath || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        res.writeHead(404); res.end("not found"); return;
      }
      res.writeHead(200, { "Content-Type": MIME[path.extname(filePath)] || "application/octet-stream" });
      fs.createReadStream(filePath).pipe(res);
    });
    srv.listen(0, "127.0.0.1", () => resolve({ srv, baseUrl: `http://127.0.0.1:${srv.address().port}` }));
  });
}

(async () => {
  const { srv, baseUrl } = await startServer();
  let browser;
  try {
    const args = process.platform === "darwin"
      ? ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"]
      : ["--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"];
    const launchOpts = { headless: true, args };
    if (process.platform === "win32") launchOpts.channel = "chrome";
    browser = await chromium.launch(launchOpts);
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    page.on("console", (m) => {
      if (m.type() === "error") console.log("[browser error]", m.text());
      else if (m.text().startsWith("[PROGRESS]")) console.log(m.text());
    });
    page.on("pageerror", (e) => console.log("[pageerror]", e.message));
    await page.goto(`${baseUrl}/`, { timeout: 30000 });
    await page.waitForFunction(() => Boolean(window.__mods), null, { timeout: 15000 });

    const report = await page.evaluate(async (phase) => {
      const { solverMod, hubMod, rangeMod } = window.__mods;
      const { WebGpuNedoSolver } = solverMod;
      const { WEBGPU_ADAPT_TIERS } = hubMod;
      const {
        ImpactSlowMotionPacer,
        KinematicBarrierController,
        LimbTearTracker,
        MovingLauncherSurface,
        PART_NAMES,
        PartCrushTracker,
        RANGE_DV_LIMITS,
      } = rangeMod;

      const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
      if (!adapter) throw new Error("No WebGPU adapter");
      const reqFeatures = [];
      if (adapter.features.has("shader-f16")) reqFeatures.push("shader-f16");
      if (adapter.features.has("timestamp-query")) reqFeatures.push("timestamp-query");
      const device = await adapter.requestDevice({ requiredFeatures: reqFeatures });
      const gpuErrors = [];
      device.addEventListener("uncapturederror", (e) => gpuErrors.push(e.error.message));

      const [meshMeta, meshBin, w32Bin, w16Bin] = await Promise.all([
        fetch("/bundle/boop_mesh.json").then((r) => r.json()),
        fetch("/bundle/boop_mesh.bin").then((r) => r.arrayBuffer()),
        fetch("/bundle/nedo_weights.bin").then((r) => r.arrayBuffer()),
        fetch("/bundle/nedo_weights_f16.bin").then((r) => r.arrayBuffer()),
      ]);

      const nVerts = meshMeta.n_verts;
      const nTets = meshMeta.n_tets;
      const restPos = new Float32Array(meshBin, meshMeta.arrays.rest.byteOffset, meshMeta.arrays.rest.byteLength / 4);
      const restMass = new Float32Array(meshBin, meshMeta.arrays.vertex_mass.byteOffset, meshMeta.arrays.vertex_mass.byteLength / 4);
      const tetsArr = new Uint32Array(meshBin, meshMeta.arrays.tets.byteOffset, meshMeta.arrays.tets.byteLength / 4);
      const dmInvArr = new Float32Array(meshBin, meshMeta.arrays.tet_dm_inv.byteOffset, meshMeta.arrays.tet_dm_inv.byteLength / 4);
      const tetVolArr = new Float32Array(meshBin, meshMeta.arrays.tet_vol.byteOffset, meshMeta.arrays.tet_vol.byteLength / 4);
      const tetPartArr = new Uint32Array(meshBin, meshMeta.arrays.tet_part.byteOffset, meshMeta.arrays.tet_part.byteLength / 4);

      let baseMass = 0, restMinY = Infinity, restCx = 0, restCy = 0, restCz = 0;
      for (let i = 0; i < nVerts; i++) {
        const m = restMass[i];
        baseMass += m;
        restCx += m * restPos[i * 3];
        restCy += m * restPos[i * 3 + 1];
        restCz += m * restPos[i * 3 + 2];
        if (restPos[i * 3 + 1] < restMinY) restMinY = restPos[i * 3 + 1];
      }
      restCx /= baseMass; restCy /= baseMass; restCz /= baseMass;

      const r3 = (v) => (Number.isFinite(v) ? Math.round(v * 1000) / 1000 : null);
      const r2 = (v) => (Number.isFinite(v) ? Math.round(v * 100) / 100 : null);
      const r1 = (v) => (Number.isFinite(v) ? Math.round(v * 10) / 10 : null);
      const pct = (xs) => {
        if (!xs.length) return null;
        const s = [...xs].sort((a, b) => a - b);
        const q = (p) => s[Math.min(s.length - 1, Math.floor(p * (s.length - 1) + 0.5))];
        return { p50: r2(q(0.5)), p95: r2(q(0.95)), max: r2(s[s.length - 1]), min: r2(s[0]) };
      };
      const roundObj = (o, fn = r2) => {
        const res = {};
        for (const [k, v] of Object.entries(o)) res[k] = fn(v);
        return res;
      };

      async function makeDumper(filename, flushCount = 60) {
        await fetch(`/clear_dump/${filename}`, { method: "POST" });
        const buf = new Float32Array(flushCount * nVerts * 3);
        let filled = 0;
        return {
          async push(posF32) {
            buf.set(posF32, filled * nVerts * 3);
            filled += 1;
            if (filled >= flushCount) {
              await fetch(`/dump/${filename}`, { method: "POST", body: new Uint8Array(buf.buffer, 0, filled * nVerts * 3 * 4) });
              filled = 0;
            }
          },
          async flush() {
            if (filled > 0) {
              await fetch(`/dump/${filename}`, { method: "POST", body: new Uint8Array(buf.buffer, 0, filled * nVerts * 3 * 4) });
              filled = 0;
            }
          },
        };
      }

      function massComAndVel(pos, vel, massScale = 1.0) {
        let cx = 0, cy = 0, cz = 0, vx = 0, vy = 0, vz = 0, mTot = 0;
        let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, minZ = Infinity, maxZ = -Infinity;
        for (let i = 0; i < nVerts; i++) {
          const m = restMass[i] * massScale;
          const px = pos[i * 3], py = pos[i * 3 + 1], pz = pos[i * 3 + 2];
          cx += m * px; cy += m * py; cz += m * pz;
          if (vel) {
            vx += m * vel[i * 3]; vy += m * vel[i * 3 + 1]; vz += m * vel[i * 3 + 2];
          }
          mTot += m;
          if (px < minX) minX = px; if (px > maxX) maxX = px;
          if (py < minY) minY = py; if (py > maxY) maxY = py;
          if (pz < minZ) minZ = pz; if (pz > maxZ) maxZ = pz;
        }
        return {
          mass: mTot,
          com: [cx / mTot, cy / mTot, cz / mTot],
          vcom: vel ? [vx / mTot, vy / mTot, vz / mTot] : [0, 0, 0],
          bbox: { minX, maxX, minY, maxY, minZ, maxZ },
        };
      }

      function centerAndRotate(srcPos, rotFn, targetCom = [0, 1.0, 0]) {
        const info = massComAndVel(srcPos, null, 1.0);
        const outP = new Float32Array(nVerts * 3);
        for (let i = 0; i < nVerts; i++) {
          const rx = srcPos[i * 3] - info.com[0];
          const ry = srcPos[i * 3 + 1] - info.com[1];
          const rz = srcPos[i * 3 + 2] - info.com[2];
          const [nx, ny, nz] = rotFn(rx, ry, rz);
          outP[i * 3] = nx + targetCom[0];
          outP[i * 3 + 1] = ny + targetCom[1];
          outP[i * 3 + 2] = nz + targetCom[2];
        }
        return outP;
      }

      async function sculptPose(mode) {
        const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
          useF16: device.features.has("shader-f16"),
          weightsFp16Bin: w16Bin,
          dt: 1 / 300,
          gravity: 0.0,
          dampingRate: 2.0,
          enableRoom: false,
          enableSelfContact: true,
          enableDat: true,
          comoving: false,
          enableRigidRef: false,
          queryRadius: 0.02,
          predictorDatRounds: 8,
        });
        s.setMaterial("jelly");
        const p0 = new Float32Array(nVerts * 3);
        const vZero = new Float32Array(nVerts * 3);
        for (let i = 0; i < nVerts; i++) {
          p0[i * 3] = restPos[i * 3];
          p0[i * 3 + 1] = restPos[i * 3 + 1] - restMinY + 1.0;
          p0[i * 3 + 2] = restPos[i * 3 + 2];
        }
        s.setStateMorton(p0, vZero);
        await s.forceDetect();
        const dv = new Float32Array(nVerts * 3);
        for (let step = 0; step < 30; step++) {
          let pxSum = 0, pySum = 0, pzSum = 0;
          for (let i = 0; i < nVerts; i++) {
            const rx = restPos[i * 3] - restCx;
            const ry = restPos[i * 3 + 1] - restCy;
            const rz = restPos[i * 3 + 2] - restCz;
            let vx = 0, vy = 0, vz = 0;
            if (mode === "tuck") {
              if (Math.abs(rx) > 0.065) {
                const w = Math.min(1.0, (Math.abs(rx) - 0.065) / 0.11);
                vx = -Math.sign(rx) * 1.15 * w; vy = -0.25 * w; vz = 0.65 * w;
              }
              if (ry < -0.06) {
                const w = Math.min(1.0, (-0.06 - ry) / 0.14);
                vy = 0.95 * w; vz = 0.55 * w; vx -= Math.sign(rx) * 0.25 * w;
              }
              if (ry > 0.09) {
                const w = Math.min(1.0, (ry - 0.09) / 0.11);
                vy = -0.55 * w; vz = 0.35 * w;
              }
            } else if (mode === "spread") {
              if (Math.abs(rx) > 0.065) {
                const w = Math.min(1.0, (Math.abs(rx) - 0.065) / 0.11);
                vx = Math.sign(rx) * 0.95 * w; vy = 0.55 * w; vz = -0.15 * w;
              }
              if (ry < -0.06) {
                const w = Math.min(1.0, (-0.06 - ry) / 0.14);
                vx += Math.sign(rx) * 0.55 * w; vy = -0.25 * w; vz = -0.15 * w;
              }
            }
            dv[i * 3] = vx; dv[i * 3 + 1] = vy; dv[i * 3 + 2] = vz;
            const m = restMass[i];
            pxSum += m * vx; pySum += m * vy; pzSum += m * vz;
          }
          for (let i = 0; i < nVerts; i++) {
            dv[i * 3] -= pxSum / baseMass;
            dv[i * 3 + 1] -= pySum / baseMass;
            dv[i * 3 + 2] -= pzSum / baseMass;
          }
          await s.applyVelocityImpulseMorton(dv, 8.0);
          await s.stepSubsteps(2, 10, { sync: true });
        }
        const sculpted = await s.readPositionsMorton();
        s.destroy();
        return sculpted;
      }

      // Compute exact CPU Stable Neo-Hookean per-part energy to cross-check GPU shader
      function cpuPartEnergyJ(pos, mu, lam) {
        const partE = new Float64Array(7);
        let total = 0;
        for (let t = 0; t < nTets; t++) {
          const i0 = tetsArr[t * 4] * 3;
          const i1 = tetsArr[t * 4 + 1] * 3;
          const i2 = tetsArr[t * 4 + 2] * 3;
          const i3 = tetsArr[t * 4 + 3] * 3;
          const d0x = pos[i1] - pos[i0], d0y = pos[i1 + 1] - pos[i0 + 1], d0z = pos[i1 + 2] - pos[i0 + 2];
          const d1x = pos[i2] - pos[i0], d1y = pos[i2 + 1] - pos[i0 + 1], d1z = pos[i2 + 2] - pos[i0 + 2];
          const d2x = pos[i3] - pos[i0], d2y = pos[i3 + 1] - pos[i0 + 1], d2z = pos[i3 + 2] - pos[i0 + 2];
          const d = t * 9;
          const r00 = dmInvArr[d], r01 = dmInvArr[d + 1], r02 = dmInvArr[d + 2];
          const r10 = dmInvArr[d + 3], r11 = dmInvArr[d + 4], r12 = dmInvArr[d + 5];
          const r20 = dmInvArr[d + 6], r21 = dmInvArr[d + 7], r22 = dmInvArr[d + 8];
          const f0x = d0x * r00 + d1x * r10 + d2x * r20;
          const f0y = d0y * r00 + d1y * r10 + d2y * r20;
          const f0z = d0z * r00 + d1z * r10 + d2z * r20;
          const f1x = d0x * r01 + d1x * r11 + d2x * r21;
          const f1y = d0y * r01 + d1y * r11 + d2y * r21;
          const f1z = d0z * r01 + d1z * r11 + d2z * r21;
          const f2x = d0x * r02 + d1x * r12 + d2x * r22;
          const f2y = d0y * r02 + d1y * r12 + d2y * r22;
          const f2z = d0z * r02 + d1z * r12 + d2z * r22;
          const c0x = f1y * f2z - f1z * f2y;
          const c0y = f1z * f2x - f1x * f2z;
          const c0z = f1x * f2y - f1y * f2x;
          const J = f0x * c0x + f0y * c0y + f0z * c0z;
          const ic = f0x * f0x + f0y * f0y + f0z * f0z + f1x * f1x + f1y * f1y + f1z * f1z + f2x * f2x + f2y * f2y + f2z * f2z;
          const stretch = J - 1.0 - mu / lam;
          const psi = Math.max(0.0, 0.5 * mu * (ic - 3.0) + 0.5 * lam * stretch * stretch - 0.5 * mu * mu / lam);
          const e = tetVolArr[t] * psi;
          partE[tetPartArr[t]] += e;
          total += e;
        }
        return { partE: Array.from(partE), total };
      }

      console.log("[PROGRESS] Sculpting tuck & spread poses...");
      const rawTuck = await sculptPose("tuck");
      const rawSpread = await sculptPose("spread");

      // Canonical Range poses (all proper SO(3) rotations):
      // - tuckDartX: head-first dart along +X (docs/RANGE.md §6: "release is the tuck, a head-first dart along the velocity")
      // - tuckDartDown: head-first dart diving along -Y (for Stage 2 Skylight Drop glass roof!)
      // - tuckBallX: compact cannonball tuck facing +X (same as earlier 120-row table for direct continuity!)
      // - spreadBellyX: belly-and-knees facing +X (high-drag / crooked wall hit)
      // - spreadBellyDown: belly-and-knees facing -Y (for Stage 2 landing on concrete floor!)
      // - backToPusherX: standing/tucked upright with back facing -X pusher (for Sling & Cannon barrel launch!)
      const poses = {
        tuckBallX: (com = [0, 1.0, 0]) => centerAndRotate(rawTuck, (x, y, z) => [z, y, -x], com),
        tuckDartX: (com = [0, 1.0, 0]) => centerAndRotate(rawTuck, (x, y, z) => [y, -x, z], com),
        tuckDartDown: (com = [0, 2.0, 0]) => centerAndRotate(rawTuck, (x, y, z) => [-x, -y, z], com),
        spreadBellyX: (com = [0, 1.0, 0]) => centerAndRotate(rawSpread, (x, y, z) => [z, y, -x], com),
        spreadBellyDown: (com = [0, 1.5, 0]) => centerAndRotate(rawSpread, (x, y, z) => [x, -z, y], com),
        standBackX: (com = [0, 1.0, 0]) => centerAndRotate(restPos, (x, y, z) => [z, y, -x], com),
        tuckBackX: (com = [0, 1.0, 0]) => centerAndRotate(rawTuck, (x, y, z) => [z, y, -x], com),
        headFirstX: (com = [0, 1.0, 0]) => centerAndRotate(restPos, (x, y, z) => [y, -x, z], com),
        crookedArmX: (com = [0, 1.0, 0]) => {
          // 40 deg yawed spread so arm/shoulder leads into the wall/barrier edge
          const c = Math.cos(0.70), s = Math.sin(0.70);
          return centerAndRotate(rawSpread, (x, y, z) => [c * x + s * z, y, -s * x + c * z], com);
        },
      };

      const out = {
        adapterInfo: adapter.info || {},
        useF16: device.features.has("shader-f16"),
        hasTimestamp: device.features.has("timestamp-query"),
        baseMassKg: r3(baseMass),
        partMassesKg: meshMeta.part_masses.map((x) => r3(x)),
        hitch: [],
        gpuCpuEnergyCheck: null,
        launches: [],
        barrierTests: [],
        stageHits: [],
        dumpedRuns: [],
      };

      // =========================================================================
      // PHASE 1: HITCH — Before vs After at 20, 40, 64 m/s (+ 50 m/s T5 baseline)
      // =========================================================================
      if (phase === "hitch" || phase === "all") {
        const runHitchCase = async (label, {
          speed,
          mode, // "before_60hz" | "before_t5" | "after_60hz"
          maxImpactSubs = 3,
          predictorDatRounds = 8,
          impactQueryRadius = 0.012,
          targetGpuMs = 12.0,
          dump = false,
        }) => {
          const wallX = 2.5;
          const tickHz = mode === "before_t5" ? 30 : 60;
          const baseDt = 1 / 300;
          const baseSubs = Math.round((1 / tickHz) / baseDt); // 5 at 60 Hz, 10 at 30 Hz
          const t5 = WEBGPU_ADAPT_TIERS[WEBGPU_ADAPT_TIERS.length - 1];
          const t2 = WEBGPU_ADAPT_TIERS[2]; // T2 60Hz 5x4-10 (normal desktop tier!)
          const tier = mode === "before_t5" ? t5 : t2;

          // Place Boop ~0.055 s before the wall so every speed has clean approach + impact + rebound + ramp-out
          const leadDist = Math.min(2.1, Math.max(0.75, speed * 0.055));
          const pRaw = poses.tuckBallX([0, 1.0, 0]);
          const bb0 = massComAndVel(pRaw, null, 1.0).bbox;
          const startShiftX = (wallX - leadDist) - bb0.maxX;
          const pStart = new Float32Array(nVerts * 3);
          const vStart = new Float32Array(nVerts * 3);
          for (let i = 0; i < nVerts; i++) {
            pStart[i * 3] = pRaw[i * 3] + startShiftX;
            pStart[i * 3 + 1] = pRaw[i * 3 + 1];
            pStart[i * 3 + 2] = pRaw[i * 3 + 2];
            vStart[i * 3] = speed;
          }

          const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
            useF16: device.features.has("shader-f16"),
            weightsFp16Bin: w16Bin,
            dt: baseDt,
            frameDt: 1 / tickHz,
            gravity: 0.0,
            enableRoom: true, floorY: 0.0, ceilY: 0.0, roomHx: wallX, roomHz: 0.0,
            enableSelfContact: true, enableDat: true, comoving: true, frameSpeedCap: null,
            enableRigidRef: true,
            queryRadius: mode === "after_60hz" ? impactQueryRadius : 0.020,
            maxSubstepsPerSubmit: 1,
            minIters: tier.minIters,
            adaptScaleTol: tier.adaptScaleTol,
            adaptGradTol: tier.adaptGradTol,
            predictorDatRounds,
          });
          s.setMaterial("gummy");
          s.setStateMorton(pStart, vStart);
          await s.forceDetect();

          // Warm up Metal compute pipelines on 1 idle step before timing so Frame 0 reflects steady-state GPU
          await s.stepSubsteps(1, tier.iterations, { sync: true, readRangeMetrics: true, maxSubstepsPerSubmit: 1 });
          s.setStateMorton(pStart, vStart);
          await s.forceDetect();

          const pacer = new ImpactSlowMotionPacer({
            baseDt,
            tickHz,
            baseSubsteps: baseSubs,
            maxImpactSubstepsPerFrame: maxImpactSubs,
            targetGpuMs,
            flightQueryRadius: impactQueryRadius,
            impactQueryRadius,
            rampInLeadSec: 0.026,
          });
          const dumper = dump ? await makeDumper(`${label}.f32`, 60) : null;
          if (dumper) await dumper.push(pStart);

          const frames = [];
          let peakWallForceN = 0;
          let peakMomForceN = 0;
          let totalWallImpulseNs = 0;
          let maxVt = 0, maxEe = 0;
          let prevVxMean = speed;
          let inContactPrev = false;
          let cameraMovedAny = false;
          const maxFrames = mode === "after_60hz" ? 130 : (mode === "before_t5" ? 12 : 18);
          let sawImpact = false;
          let postRecoveryFrames = 0;

          for (let f = 0; f < maxFrames; f++) {
            const t0 = performance.now();
            let frameGpu = 0;
            let frameSubs = 0;
            let hitWallThisFrame = false;
            let framePeakForceN = 0;
            let frameTimeScale = 1.0;
            let frameSplit = 1;
            let dumpPos = null;

            if (mode === "after_60hz") {
              const off = s.frame.offset;
              const fv = s.frame.velocity;
              const aabb = {
                min: [s._cachedPosAabb.min[0] + off[0], s._cachedPosAabb.min[1] + off[1], s._cachedPosAabb.min[2] + off[2]],
                max: [s._cachedPosAabb.max[0] + off[0], s._cachedPosAabb.max[1] + off[1], s._cachedPosAabb.max[2] + off[2]],
              };
              const vmin = [s._cachedVelStats.vmin[0] + fv[0], s._cachedVelStats.vmin[1] + fv[1], s._cachedVelStats.vmin[2] + fv[2]];
              const vmax = [s._cachedVelStats.vmax[0] + fv[0], s._cachedVelStats.vmax[1] + fv[1], s._cachedVelStats.vmax[2] + fv[2]];
              const plan = pacer.planFrame({
                aabb,
                vmin,
                vmax,
                surfaces: [{ axis: "x", pos: wallX, dir: 1 }],
                inContact: inContactPrev,
              });
              if (plan.cameraMoved) cameraMovedAny = true;
              frameTimeScale = plan.timeScale;
              frameSplit = plan.curSplit;
              if (Math.abs(s.config.dt - plan.dtSub) > 1e-8) {
                s.setConfig({ dt: plan.dtSub, frameDt: 1 / tickHz });
              }
              const res = await s.stepSubsteps(plan.nSubsteps, tier.iterations, {
                sync: true,
                readPositions: dump,
                readRangeMetrics: true,
                maxSubstepsPerSubmit: 1,
              });
              if (res.gpuMs != null) {
                frameGpu += res.gpuMs;
                pacer.observeFrameGpuMs(res.gpuMs, plan.nSubsteps);
              }
              frameSubs = plan.nSubsteps;
              if (res.datMeta) {
                if (res.datMeta.vtCount > maxVt) maxVt = res.datMeta.vtCount;
                if (res.datMeta.eeCount > maxEe) maxEe = res.datMeta.eeCount;
              }
              const curVxMean = s._cachedVelStats.mean[0] + s.frame.velocity[0];
              const wf = res.rangeMetrics ? res.rangeMetrics.wallRightForceN : 0;
              const momF = Math.max(0, (baseMass * (prevVxMean - curVxMean)) / plan.simDt);
              prevVxMean = curVxMean;
              framePeakForceN = Math.max(wf, momF);
              if (wf > peakWallForceN) peakWallForceN = wf;
              if (momF > peakMomForceN) peakMomForceN = momF;
              totalWallImpulseNs += momF * plan.simDt;
              const maxXAfter = s._cachedPosAabb.max[0] + s.frame.offset[0];
              inContactPrev = wf > 10.0 || maxXAfter >= wallX - 0.005;
              hitWallThisFrame = inContactPrev;
              if (hitWallThisFrame) sawImpact = true;
              if (dumper && res.positions) dumpPos = res.positions;
            } else {
              // BEFORE: unpaced adaptive split (packs all baseSubs * curSplit substeps into ONE display frame!)
              for (let bs = 0; bs < baseSubs; bs++) {
                const maxX = s._cachedPosAabb.max[0] + s.frame.offset[0];
                const vxMax = Math.max(
                  Math.abs(s._cachedVelStats.vmax[0] + s.frame.velocity[0]),
                  Math.abs(s._cachedVelStats.vmin[0] + s.frame.velocity[0])
                );
                const nearWall = (wallX - maxX) < Math.max(0.05, vxMax * baseDt * 2.0);
                const curSplit = (nearWall && vxMax > 12.0)
                  ? Math.min(8, Math.max(1, Math.ceil((vxMax * baseDt) / 0.034)))
                  : 1;
                frameSplit = Math.max(frameSplit, curSplit);
                const dtSub = baseDt / curSplit;
                if (Math.abs(s.config.dt - dtSub) > 1e-8) {
                  s.setConfig({ dt: dtSub, frameDt: 1 / tickHz });
                }
                for (let ss = 0; ss < curSplit; ss++) {
                  const res = await s.stepSubsteps(1, tier.iterations, {
                    sync: true,
                    readPositions: false,
                    readRangeMetrics: true,
                    maxSubstepsPerSubmit: 1,
                  });
                  if (res.gpuMs != null) frameGpu += res.gpuMs;
                  frameSubs += 1;
                  if (res.datMeta) {
                    if (res.datMeta.vtCount > maxVt) maxVt = res.datMeta.vtCount;
                    if (res.datMeta.eeCount > maxEe) maxEe = res.datMeta.eeCount;
                  }
                  const curVxMean = s._cachedVelStats.mean[0] + s.frame.velocity[0];
                  const wf = res.rangeMetrics ? res.rangeMetrics.wallRightForceN : 0;
                  const momF = Math.max(0, (baseMass * (prevVxMean - curVxMean)) / dtSub);
                  prevVxMean = curVxMean;
                  const effF = Math.max(wf, momF);
                  if (effF > framePeakForceN) framePeakForceN = effF;
                  if (wf > peakWallForceN) peakWallForceN = wf;
                  if (momF > peakMomForceN) peakMomForceN = momF;
                  totalWallImpulseNs += momF * dtSub;
                  if (wf > 10.0 || (s._cachedPosAabb.max[0] + s.frame.offset[0]) >= wallX - 0.005) {
                    hitWallThisFrame = true;
                  }
                }
              }
            }
            const wallMs = performance.now() - t0;
            // Push dump AFTER stopping the frame timer so localhost HTTP flush is never charged to frame wallMs
            if (dumper && dumpPos) await dumper.push(dumpPos);
            frames.push({
              f,
              subs: frameSubs,
              split: frameSplit,
              timeScale: r3(frameTimeScale),
              gpuMs: r2(frameGpu),
              wallMs: r2(wallMs),
              wallKn: r2(framePeakForceN / 1000),
              hitWall: hitWallThisFrame,
            });
            if (mode === "after_60hz" && sawImpact && !hitWallThisFrame && frameTimeScale >= 0.999) {
              postRecoveryFrames += 1;
              if (postRecoveryFrames >= 5) break;
            }
          }

          if (dumper) {
            await dumper.flush();
            out.dumpedRuns.push({ label, wallX, kind: "hitch" });
          }

          // When after_60hz runs 1 substep/frame during impact, peakMomForceN IS already exact per-substep!
          let exactSubstepPeakKn = r2(peakMomForceN / 1000);

          const endMeta = await s.readDatMeta();
          s.destroy();

          const allGpu = frames.map((x) => x.gpuMs);
          const allWall = frames.map((x) => x.wallMs);
          const impGpu = frames.filter((x) => x.hitWall).map((x) => x.gpuMs);
          const impWall = frames.filter((x) => x.hitWall).map((x) => x.wallMs);
          const timeScales = frames.map((x) => x.timeScale);
          const rec = {
            label,
            speed,
            mode,
            tier: tier.name,
            tickBudgetMs: r2(1000 / tickHz),
            maxImpactSubs,
            impactQueryRadius,
            predictorDatRounds,
            allGpuMs: pct(allGpu),
            impactGpuMs: pct(impGpu),
            allWallMs: pct(allWall),
            impactWallMs: pct(impWall),
            peakMomForceKn: exactSubstepPeakKn,
            peakPenaltyForceKn: r2(peakWallForceN / 1000),
            totalImpulseNs: r2(totalWallImpulseNs),
            maxVt,
            maxEe,
            minTimeScale: r3(Math.min(...timeScales)),
            endTimeScale: timeScales[timeScales.length - 1],
            slowMoFrames: frames.filter((x) => x.timeScale < 0.999).length,
            cameraMoved: cameraMovedAny,
            refreshes: endMeta.totalRefreshes,
            frames,
          };
          console.log(
            `[PROGRESS] hitch ${label}: gpuMax=${rec.allGpuMs.max}ms wallMax=${rec.allWallMs.max}ms ` +
            `budget=${rec.tickBudgetMs}ms peakF=${rec.peakMomForceKn}kN vt=${maxVt} ee=${maxEe} minTS=${rec.minTimeScale} endTS=${rec.endTimeScale}`
          );
          return rec;
        };

        for (const speed of [20, 40, 64]) {
          out.hitch.push(await runHitchCase(`before_60hz_${speed}ms`, { speed, mode: "before_60hz", predictorDatRounds: 16 }));
          out.hitch.push(await runHitchCase(`after_60hz_rq8_${speed}ms`, { speed, mode: "after_60hz", maxImpactSubs: 1, predictorDatRounds: speed >= 50 ? 9 : 8, impactQueryRadius: 0.008, targetGpuMs: 11.5, dump: true }));
        }
        // Continuity check at 50 m/s
        out.hitch.push(await runHitchCase("before_t5_50ms", { speed: 50, mode: "before_t5", predictorDatRounds: 16 }));
        out.hitch.push(await runHitchCase("after_60hz_rq8_50ms", { speed: 50, mode: "after_60hz", maxImpactSubs: 1, predictorDatRounds: 9, impactQueryRadius: 0.008, targetGpuMs: 11.5 }));
      }

      // =========================================================================
      // PHASE 2: SECTION 6 MEASURES + LAUNCHERS + BARRIER + SIX-STAGE KEY HITS
      // =========================================================================
      if (phase === "sec6" || phase === "all") {
        // 2.0 Verify GPU tet energy matches exact CPU Stable Neo-Hookean tet energy
        {
          const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
            useF16: device.features.has("shader-f16"),
            weightsFp16Bin: w16Bin,
            dt: 1 / 300, gravity: 0, enableRoom: false, enableSelfContact: true, enableDat: true, comoving: false,
          });
          s.setMaterial("gummy");
          const pDef = poses.tuckBallX([0, 1.0, 0]);
          s.setStateMorton(pDef, new Float32Array(nVerts * 3));
          const gpuM = await s.readRangeMetrics();
          const cpuM = cpuPartEnergyJ(pDef, s.config.mu, s.config.lam);
          let maxRelErr = 0;
          for (let p = 0; p < 7; p++) {
            const rel = Math.abs(gpuM.partEnergyJ[p] - cpuM.partE[p]) / Math.max(1e-6, cpuM.partE[p]);
            if (rel > maxRelErr) maxRelErr = rel;
          }
          out.gpuCpuEnergyCheck = {
            gpuTotalJ: r3(gpuM.totalEnergyJ),
            cpuTotalJ: r3(cpuM.total),
            maxPartRelErr: Number(maxRelErr.toExponential(3)),
            gpuPartJ: gpuM.partEnergyJ.map((x) => r3(x)),
            cpuPartJ: cpuM.partE.map((x) => r3(x)),
          };
          console.log(`[PROGRESS] gpuCpuEnergyCheck: gpu=${r3(gpuM.totalEnergyJ)}J cpu=${r3(cpuM.total)}J maxRelErr=${out.gpuCpuEnergyCheck.maxPartRelErr}`);
          s.destroy();
        }

        // 2.1 Section 6(c): Real moving-surface launches (Sling 1.80 m vs Spring Cannon 0.30 m)
        const runLaunch = async (label, {
          kind, targetSpeed, strokeM, poseKey = "tuckBackX", material = "gummy", massScale = 1.0, profile = "cosine", dump = false,
        }) => {
          const pStart = poses[poseKey]([0, 1.5, 0]);
          const vStart = new Float32Array(nVerts * 3);
          const startD = MovingLauncherSurface.startPlaneBehindBody(pStart, 0.0, 0.0015);
          const launcher = new MovingLauncherSurface({ kind, targetSpeed, strokeM, angleRad: 0.0, startD, profile });
          // Pick substep dt so peak pusher displacement per substep <= 10 mm (and >= 40 substeps over cannon stroke)
          const minSubsForStroke = kind === "cannon" ? 40 : 48;
          const dtFromSubs = launcher.durationSec / minSubsForStroke;
          const dtSub = Math.min(1 / 300, Math.min(0.010 / Math.max(1, targetSpeed), dtFromSubs));
          // Snap dtSub to integer divisor of 1/300
          const split = Math.min(12, Math.max(1, Math.ceil((1 / 300) / dtSub)));
          const dt = (1 / 300) / split;

          const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
            useF16: device.features.has("shader-f16"),
            weightsFp16Bin: w16Bin,
            dt,
            gravity: 0.0,
            enableRoom: false,
            enableSelfContact: true, enableDat: true, comoving: true, frameSpeedCap: null,
            enableRigidRef: true,
            queryRadius: 0.014,
            massScale,
            predictorDatRounds: 12,
          });
          s.setMaterial(material);
          s.setStateMorton(pStart, vStart);
          await s.forceDetect();

          const crush = new PartCrushTracker({ windowSec: 0.050 });
          const tear = new LimbTearTracker(meshMeta.limb_bones, { holdSec: 0.033 });
          const dumper = dump ? await makeDumper(`${label}.f32`, 60) : null;
          if (dumper) await dumper.push(pStart);

          // Run full stroke + 0.08 s post-release ringdown (captures full 50 ms crush window & 33 ms tear window!)
          const totalSec = launcher.durationSec + 0.080;
          const nSubs = Math.ceil(totalSec / dt);
          const totalMass = baseMass * massScale;
          let prevVx = 0;
          let peakPusherKn = 0;
          let exitSpeed = 0;
          let exitRecorded = false;
          let simT = 0;

          for (let k = 0; k < nSubs; k++) {
            const pVec = launcher.pusherVecForSubstep(simT, dt);
            s.config.pusher = pVec;
            const res = await s.stepSubsteps(1, 10, { sync: true, readPositions: true, readRangeMetrics: true });
            simT += dt;
            const curVx = s._cachedVelStats.mean[0] + s.frame.velocity[0];
            const momKn = Math.max(0, (totalMass * (curVx - prevVx)) / dt) / 1000;
            prevVx = curVx;
            if (res.rangeMetrics) {
              const pfKn = Math.max(res.rangeMetrics.pusherForceN / 1000, pVec[1] > 0.5 ? momKn : 0);
              if (pfKn > peakPusherKn) peakPusherKn = pfKn;
              crush.push(dt, res.rangeMetrics.partEnergyPerKg);
            }
            tear.pushPositions(dt, res.positions);
            if (dumper && (k % Math.max(1, Math.floor(split / 2)) === 0)) await dumper.push(res.positions);
            if (!exitRecorded && simT >= launcher.durationSec + 0.005) {
              const st = await s.readStateMorton();
              const info = massComAndVel(st.positions, st.velocity, massScale);
              exitSpeed = info.vcom[0];
              exitRecorded = true;
            }
          }
          if (dumper) {
            await dumper.flush();
            out.dumpedRuns.push({ label, wallX: null, kind: "launch" });
          }
          s.destroy();

          const cSnap = crush.snapshot();
          const tSnap = tear.snapshot();
          const rec = {
            label,
            kind,
            poseKey,
            material,
            massScale,
            strokeM: launcher.strokeM,
            targetSpeed,
            strokeMs: r2(launcher.durationSec * 1000),
            peakAccelG: r1(launcher.peakAccel / 9.81),
            achievedExitSpeed: r2(exitSpeed),
            peakPusherKn: r2(peakPusherKn),
            crush50ms: roundObj(cSnap.peak50ms, r1),
            crushInstant: roundObj(cSnap.peakInstant, r1),
            tearHeld33ms: roundObj(tSnap.peakHeld, r3),
            tearInstant: roundObj(tSnap.peakInstant, r3),
            dvBareEval: {
              whole: crush.evaluate({}).whole && tear.evaluate({}).whole,
              worstPart: crush.evaluate({}).worstPart,
              worstRatio: r2(crush.evaluate({}).worstRatio),
            },
            dvChest1Eval: {
              whole: crush.evaluate({ chestPad: 1 }).whole && tear.evaluate({}).whole,
              worstPart: crush.evaluate({ chestPad: 1 }).worstPart,
              worstRatio: r2(crush.evaluate({ chestPad: 1 }).worstRatio),
            },
            dvChest2Eval: {
              whole: crush.evaluate({ chestPad: 2 }).whole && tear.evaluate({}).whole,
              worstPart: crush.evaluate({ chestPad: 2 }).worstPart,
              worstRatio: r2(crush.evaluate({ chestPad: 2 }).worstRatio),
            },
          };
          console.log(
            `[PROGRESS] launch ${label}: v=${rec.achievedExitSpeed}/${targetSpeed}m/s F=${rec.peakPusherKn}kN ` +
            `torso50=${rec.crush50ms.torso} pelvis50=${rec.crush50ms.pelvis} head50=${rec.crush50ms.head} J/kg ` +
            `tearMax=${r3(Math.max(...Object.values(tSnap.peakHeld)))}`
          );
          return rec;
        };

        out.launches.push(await runLaunch("sling_14_tuck",   { kind: "sling",  targetSpeed: 14, strokeM: 1.80, poseKey: "tuckBackX" }));
        out.launches.push(await runLaunch("sling_20_tuck",   { kind: "sling",  targetSpeed: 20, strokeM: 1.80, poseKey: "tuckBackX" }));
        out.launches.push(await runLaunch("sling_26_tuck",   { kind: "sling",  targetSpeed: 26, strokeM: 1.80, poseKey: "tuckBackX", dump: true }));
        out.launches.push(await runLaunch("cannon_18_tuck",  { kind: "cannon", targetSpeed: 18, strokeM: 0.30, poseKey: "tuckBackX" }));
        out.launches.push(await runLaunch("cannon_26_tuck",  { kind: "cannon", targetSpeed: 26, strokeM: 0.30, poseKey: "tuckBackX" }));
        out.launches.push(await runLaunch("cannon_30_tuck",  { kind: "cannon", targetSpeed: 30, strokeM: 0.30, poseKey: "tuckBackX" }));
        out.launches.push(await runLaunch("cannon_34_tuck",  { kind: "cannon", targetSpeed: 34, strokeM: 0.30, poseKey: "tuckBackX", dump: true }));
        out.launches.push(await runLaunch("cannon_42_tuck_34exit", { kind: "cannon", targetSpeed: 42, strokeM: 0.30, poseKey: "tuckBackX" }));
        out.launches.push(await runLaunch("cannon_34_stand", { kind: "cannon", targetSpeed: 34, strokeM: 0.30, poseKey: "standBackX" }));
        out.launches.push(await runLaunch("cannon_34_rubber",{ kind: "cannon", targetSpeed: 34, strokeM: 0.30, poseKey: "tuckBackX", material: "rubber" }));
        out.launches.push(await runLaunch("cannon_34_heavy", { kind: "cannon", targetSpeed: 34, strokeM: 0.30, poseKey: "tuckBackX", massScale: 1.3 }));

        // Helper for barrier / wall / floor impact simulations with full Section 6 measures
        const runImpact = async (label, {
          poseKey = "tuckDartX",
          vx = 20,
          vy = 0,
          material = "gummy",
          massScale = 1.0,
          barrierBox = null, // [xMin, xMax, yMin, yMax]
          impulseNeedNs = 0, // 0 => unbreakable solid wall/barrier
          faceMode = "+x",
          floorY = 0.0,
          enableFloor = false,
          gravity = 0.0,
          simDuration = 0.12,
          dump = false,
          secondBarrier = null, // optional sequential barrier test!
        }) => {
          const speed = Math.hypot(vx, vy);
          const split = Math.min(8, Math.max(1, Math.ceil((speed * (1 / 300)) / 0.030)));
          const dt = (1 / 300) / split;

          // Position Boop 0.04 m before target contact face
          const baseP = poses[poseKey]([0, 1.5, 0]);
          const bb0 = massComAndVel(baseP, null, 1.0).bbox;
          let shiftX = 0, shiftY = 0;
          if (barrierBox) {
            if (faceMode === "+x") {
              shiftX = (barrierBox[0] - 0.045) - bb0.maxX;
              shiftY = (0.5 * (barrierBox[2] + barrierBox[3])) - 0.5 * (bb0.minY + bb0.maxY);
            } else if (faceMode === "-y") {
              shiftX = (0.5 * (barrierBox[0] + barrierBox[1])) - 0.5 * (bb0.minX + bb0.maxX);
              shiftY = (barrierBox[3] + 0.045) - bb0.minY;
            }
          } else if (enableFloor) {
            shiftY = (floorY + 0.045) - bb0.minY;
          }
          const pStart = new Float32Array(nVerts * 3);
          const vStart = new Float32Array(nVerts * 3);
          for (let i = 0; i < nVerts; i++) {
            pStart[i * 3] = baseP[i * 3] + shiftX;
            pStart[i * 3 + 1] = baseP[i * 3 + 1] + shiftY;
            pStart[i * 3 + 2] = baseP[i * 3 + 2];
            vStart[i * 3] = vx;
            vStart[i * 3 + 1] = vy;
          }

          const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
            useF16: device.features.has("shader-f16"),
            weightsFp16Bin: w16Bin,
            dt,
            gravity,
            enableRoom: enableFloor,
            floorY,
            ceilY: 0.0,
            roomHx: 0.0,
            roomHz: 0.0,
            enableSelfContact: true, enableDat: true, comoving: true, frameSpeedCap: null,
            enableRigidRef: true,
            massScale,
            predictorDatRounds: 12,
            barrier: barrierBox ? barrierBox.slice() : [0, 0, 0, 0],
          });
          s.setMaterial(material);
          s.setStateMorton(pStart, vStart);
          await s.forceDetect();

          const barCtrl = barrierBox
            ? new KinematicBarrierController({ box: barrierBox, impulseNeedNs, faceMode })
            : null;
          let bar2Ctrl = secondBarrier
            ? new KinematicBarrierController({ box: secondBarrier.box, impulseNeedNs: secondBarrier.impulseNeedNs, faceMode: secondBarrier.faceMode || "+x" })
            : null;
          let usingBar2 = false;

          const crush = new PartCrushTracker({ windowSec: 0.050 });
          const tear = new LimbTearTracker(meshMeta.limb_bones, { holdSec: 0.033 });
          const dumper = dump ? await makeDumper(`${label}.f32`, 60) : null;
          if (dumper) await dumper.push(pStart);

          const nSubs = Math.ceil(simDuration / dt);
          const totalMass = baseMass * massScale;
          let prevVx = vx;
          let prevVy = vy;
          let peakFloorKn = 0;
          let floorImpulseNs = 0;
          let simT = 0;
          let maxXSeen = -Infinity;
          let minYSeen = Infinity;
          let exitSpeedAfterBreak = null;
          let preBreakPenMm = 0;

          for (let k = 1; k <= nSubs; k++) {
            const res = await s.stepSubsteps(1, 10, { sync: true, readPositions: true, readRangeMetrics: true });
            simT += dt;
            const rm = res.rangeMetrics;
            const curVx = s._cachedVelStats.mean[0] + s.frame.velocity[0];
            const curVy = s._cachedVelStats.mean[1] + s.frame.velocity[1];
            const momImpPosX = Math.max(0.0, totalMass * (prevVx - curVx));
            const momImpNegY = Math.max(0.0, totalMass * (curVy - prevVy + gravity * dt));
            prevVx = curVx;
            prevVy = curVy;

            if (rm) {
              crush.push(dt, rm.partEnergyPerKg);
              if (enableFloor && (!barCtrl || barCtrl.broken)) {
                const effFloorImp = Math.max(rm.floorForceN * dt, (rm.floorForceN > 1.0 ? momImpNegY : 0.0));
                const ffKn = (effFloorImp / dt) / 1000;
                if (ffKn > peakFloorKn) peakFloorKn = ffKn;
                floorImpulseNs += effFloorImp;
              }
            }
            tear.pushPositions(dt, res.positions);

            // Check strict zero penetration into active barrier BEFORE break
            if (!usingBar2 && barCtrl && !barCtrl.broken) {
              const bx0 = barCtrl.initialBox[0], bx1 = barCtrl.initialBox[1];
              const by0 = barCtrl.initialBox[2], by1 = barCtrl.initialBox[3];
              for (let i = 0; i < nVerts; i++) {
                const px = res.positions[i * 3], py = res.positions[i * 3 + 1];
                if (px > bx0 && px < bx1 && py > by0 && py < by1) {
                  const pen = Math.min(px - bx0, bx1 - px, py - by0, by1 - py) * 1000;
                  if (pen > preBreakPenMm) preBreakPenMm = pen;
                }
              }
            }

            if (barCtrl && !usingBar2) {
              const momImp = faceMode === "-y" ? momImpNegY : momImpPosX;
              const bRes = barCtrl.observeSubstep({
                barrierForce: rm ? rm.barrierForce : [0, 0, 0],
                barrierContacts: rm ? rm.barrierContacts : 0,
                momentumImpulseNs: momImp,
                dt,
                substepIndex: k,
                simTime: simT,
              });
              if (bRes.brokeNow) {
                if (bar2Ctrl) {
                  usingBar2 = true;
                  s.setConfig({ barrier: bar2Ctrl.activeBox });
                } else {
                  s.setConfig({ barrier: [0, 0, 0, 0] });
                }
                const st = await s.readStateMorton();
                const info = massComAndVel(st.positions, st.velocity, massScale);
                exitSpeedAfterBreak = faceMode === "-y" ? -info.vcom[1] : info.vcom[0];
              }
            } else if (bar2Ctrl && usingBar2) {
              const momImp2 = bar2Ctrl.faceMode === "-y" ? momImpNegY : momImpPosX;
              const b2Res = bar2Ctrl.observeSubstep({
                barrierForce: rm ? rm.barrierForce : [0, 0, 0],
                barrierContacts: rm ? rm.barrierContacts : 0,
                momentumImpulseNs: momImp2,
                dt,
                substepIndex: k,
                simTime: simT,
              });
              if (b2Res.brokeNow) {
                s.setConfig({ barrier: [0, 0, 0, 0] });
              }
            }

            for (let i = 0; i < nVerts; i++) {
              const px = res.positions[i * 3], py = res.positions[i * 3 + 1];
              if (px > maxXSeen) maxXSeen = px;
              if (py < minYSeen) minYSeen = py;
            }
            if (dumper && (k % Math.max(1, Math.floor(split / 2)) === 0)) await dumper.push(res.positions);
          }

          const endSt = await s.readStateMorton();
          const endInfo = massComAndVel(endSt.positions, endSt.velocity, massScale);
          if (dumper) {
            await dumper.flush();
            out.dumpedRuns.push({ label, wallX: null, kind: "impact" });
          }
          s.destroy();

          const cSnap = crush.snapshot();
          const tSnap = tear.snapshot();
          const rec = {
            label,
            poseKey,
            vx,
            vy,
            speed: r2(speed),
            material,
            massScale,
            impulseNeedNs,
            faceMode,
            broken: barCtrl ? barCtrl.broken : null,
            breakSubstep: barCtrl ? barCtrl.breakSubstep : null,
            breakSimMs: barCtrl && barCtrl.breakSimTime != null ? r2(barCtrl.breakSimTime * 1000) : null,
            summedImpulseNs: barCtrl ? r2(barCtrl.summedImpulseNs) : r2(floorImpulseNs),
            peakForceKn: barCtrl ? r2(barCtrl.peakForceN / 1000) : r2(peakFloorKn),
            preBreakPenMm: r3(preBreakPenMm),
            exitSpeedAfterBreak: exitSpeedAfterBreak != null ? r2(exitSpeedAfterBreak) : null,
            endVcom: [r2(endInfo.vcom[0]), r2(endInfo.vcom[1])],
            endCom: [r2(endInfo.com[0]), r2(endInfo.com[1])],
            punchedThrough: barCtrl ? (faceMode === "+x" ? maxXSeen > barCtrl.initialBox[1] : minYSeen < barCtrl.initialBox[2]) : null,
            secondBroken: bar2Ctrl ? bar2Ctrl.broken : null,
            secondImpulseNs: bar2Ctrl ? r2(bar2Ctrl.summedImpulseNs) : null,
            crush50ms: roundObj(cSnap.peak50ms, r1),
            crushInstant: roundObj(cSnap.peakInstant, r1),
            tearHeld33ms: roundObj(tSnap.peakHeld, r3),
            tearInstant: roundObj(tSnap.peakInstant, r3),
          };
          console.log(
            `[PROGRESS] impact ${label}: F=${rec.peakForceKn}kN J=${rec.summedImpulseNs}Ns broke=${rec.broken} ` +
            `vOut=${rec.exitSpeedAfterBreak ?? rec.endVcom[0]}m/s head50=${rec.crush50ms.head} torso50=${rec.crush50ms.torso} ` +
            `leg50=${Math.max(rec.crush50ms.leg_l, rec.crush50ms.leg_r)} arm50=${Math.max(rec.crush50ms.arm_l, rec.crush50ms.arm_r)} ` +
            `tearMax=${r3(Math.max(...Object.values(tSnap.peakHeld)))}`
          );
          return rec;
        };

        // 2.2 Section 6(d): Kinematic box barrier punch-through & bounce-off verification
        out.barrierTests.push(await runImpact("bar_vert_weak_bounce", {
          poseKey: "tuckDartX", vx: 12, barrierBox: [2.0, 2.25, 0.0, 3.0], impulseNeedNs: 95.0, faceMode: "+x", simDuration: 0.12,
        }));
        out.barrierTests.push(await runImpact("bar_vert_break_punch", {
          poseKey: "tuckDartX", vx: 26, barrierBox: [2.0, 2.25, 0.0, 3.0], impulseNeedNs: 95.0, faceMode: "+x", simDuration: 0.12, dump: true,
        }));
        out.barrierTests.push(await runImpact("bar_horiz_glass_break", {
          poseKey: "tuckDartDown", vx: 0, vy: -18, barrierBox: [-1.0, 3.0, 1.0, 1.18], impulseNeedNs: 55.0, faceMode: "-y", gravity: 9.81, enableFloor: true, floorY: 0.0, simDuration: 0.16, dump: true,
        }));
        out.barrierTests.push(await runImpact("bar_edge_snag_tear", {
          // Crooked arm snag against upper barrier corner to test 33 ms limb tear stretch!
          poseKey: "crookedArmX", vx: 30, barrierBox: [2.0, 2.25, 0.0, 1.48], impulseNeedNs: 0, faceMode: "+x", simDuration: 0.12,
        }));

        // 2.3 Six-stage key hits sweep (measure real solver forces, impulses, and 50 ms per-part crush across all 6 stages!)
        for (const [lbl, opts] of [
          // Stage 1: Cardboard Door (Sling 1: 10, 12, 14, 16 m/s tuck vs spread, solid impulse curve + break)
          ["st1_cardboard_10_tuck",   { poseKey: "tuckDartX",    vx: 10, barrierBox: [2.0, 2.2, 0, 3], impulseNeedNs: 0 }],
          ["st1_cardboard_12_tuck",   { poseKey: "tuckDartX",    vx: 12, barrierBox: [2.0, 2.2, 0, 3], impulseNeedNs: 0 }],
          ["st1_cardboard_14_tuck",   { poseKey: "tuckDartX",    vx: 14, barrierBox: [2.0, 2.2, 0, 3], impulseNeedNs: 0 }],
          ["st1_cardboard_14_spread", { poseKey: "spreadBellyX", vx: 14, barrierBox: [2.0, 2.2, 0, 3], impulseNeedNs: 0 }],
          ["st1_cardboard_14_break",  { poseKey: "tuckDartX",    vx: 14, barrierBox: [2.0, 2.2, 0, 3], impulseNeedNs: 62 }],
          ["st1_cardboard_16_break",  { poseKey: "tuckDartX",    vx: 16, barrierBox: [2.0, 2.2, 0, 3], impulseNeedNs: 62 }],

          // Stage 2: Skylight Drop (glass roof dive + concrete floor landing: spread vs tuck)
          ["st2_glass_12_dive",       { poseKey: "tuckDartDown",    vx: 0, vy: -12, barrierBox: [-1, 3, 1.2, 1.38], impulseNeedNs: 0, faceMode: "-y", gravity: 9.81 }],
          ["st2_glass_16_dive",       { poseKey: "tuckDartDown",    vx: 0, vy: -16, barrierBox: [-1, 3, 1.2, 1.38], impulseNeedNs: 0, faceMode: "-y", gravity: 9.81 }],
          ["st2_glass_18_break",      { poseKey: "tuckDartDown",    vx: 0, vy: -18, barrierBox: [-1, 3, 1.2, 1.38], impulseNeedNs: 72, faceMode: "-y", gravity: 9.81, enableFloor: true, floorY: 0.0, simDuration: 0.22 }],
          ["st2_floor_10_spread",     { poseKey: "spreadBellyDown", vx: 0, vy: -10, enableFloor: true, floorY: 0.0, gravity: 9.81 }],
          ["st2_floor_14_spread",     { poseKey: "spreadBellyDown", vx: 0, vy: -14, enableFloor: true, floorY: 0.0, gravity: 9.81 }],
          ["st2_floor_18_spread",     { poseKey: "spreadBellyDown", vx: 0, vy: -18, enableFloor: true, floorY: 0.0, gravity: 9.81 }],
          ["st2_floor_18_tuck",       { poseKey: "tuckDartDown",    vx: 0, vy: -18, enableFloor: true, floorY: 0.0, gravity: 9.81 }],

          // Stage 3: Bullseye Bell (0.5 kN target + concrete backstop at 14..26 m/s)
          ["st3_backstop_14_spread",  { poseKey: "spreadBellyX", vx: 14, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],
          ["st3_backstop_18_spread",  { poseKey: "spreadBellyX", vx: 18, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],
          ["st3_backstop_22_spread",  { poseKey: "spreadBellyX", vx: 22, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],
          ["st3_backstop_18_tuck",    { poseKey: "tuckDartX",    vx: 18, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],
          ["st3_backstop_24_tuck",    { poseKey: "tuckDartX",    vx: 24, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],

          // Stage 4: Brick Wall (dv 3.0 kN -> square helmet hit vs bare vs crooked across 18..34 m/s)
          ["st4_brick_18_tuck_solid", { poseKey: "tuckDartX",    vx: 18, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],
          ["st4_brick_22_tuck_solid", { poseKey: "tuckDartX",    vx: 22, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],
          ["st4_brick_26_tuck_solid", { poseKey: "tuckDartX",    vx: 26, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],
          ["st4_brick_22_tuck_h1",    { poseKey: "tuckDartX",    vx: 22, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 115, massScale: 1.15 }],
          ["st4_brick_26_tuck_h1",    { poseKey: "tuckDartX",    vx: 26, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 115, massScale: 1.15 }],
          ["st4_brick_26_crooked",    { poseKey: "crookedArmX",  vx: 26, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 115 }],
          ["st4_brick_26_spread",     { poseKey: "spreadBellyX", vx: 26, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 115 }],
          ["st4_brick_30_tuck_h1",    { poseKey: "tuckDartX",    vx: 30, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 115, massScale: 1.15 }],
          ["st4_brick_34_tuck_solid", { poseKey: "tuckDartX",    vx: 34, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 0 }],

          // Stage 5: Skip and Dunk (bounce pad Rubber vs Dough vs Gummy at 22 m/s, -25 deg + wood shutter)
          ["st5_skip_rubber",         { poseKey: "tuckBallX",    vx: 20.0, vy: -9.3, material: "rubber", enableFloor: true, floorY: 0.0, gravity: 9.81, simDuration: 0.14 }],
          ["st5_skip_gummy",          { poseKey: "tuckBallX",    vx: 20.0, vy: -9.3, material: "gummy",  enableFloor: true, floorY: 0.0, gravity: 9.81, simDuration: 0.14 }],
          ["st5_skip_dough",          { poseKey: "tuckBallX",    vx: 20.0, vy: -9.3, material: "dough",  enableFloor: true, floorY: 0.0, gravity: 9.81, simDuration: 0.14 }],
          ["st5_shutter_18_rubber",   { poseKey: "tuckDartX",    vx: 18, material: "rubber", barrierBox: [2.0, 2.25, 0, 3], impulseNeedNs: 90 }],
          ["st5_shutter_22_rubber",   { poseKey: "tuckDartX",    vx: 22, material: "rubber", barrierBox: [2.0, 2.25, 0, 3], impulseNeedNs: 90 }],
          ["st5_shutter_26_rubber",   { poseKey: "tuckDartX",    vx: 26, material: "rubber", barrierBox: [2.0, 2.25, 0, 3], impulseNeedNs: 90 }],

          // Stage 6: The Big Wall (30, 34 m/s Big Brick + 2-barrier punch-through!)
          ["st6_bigwall_26_tuck",     { poseKey: "tuckDartX",    vx: 26, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 140, massScale: 1.25 }],
          ["st6_bigwall_30_tuck",     { poseKey: "tuckDartX",    vx: 30, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 140, massScale: 1.25 }],
          ["st6_bigwall_34_tuck",     { poseKey: "tuckDartX",    vx: 34, barrierBox: [2.0, 2.3, 0, 3], impulseNeedNs: 140, massScale: 1.25 }],
          ["st6_chain_34_two_bars",   {
            poseKey: "tuckDartX", vx: 34, massScale: 1.25,
            barrierBox: [2.0, 2.2, 0, 3], impulseNeedNs: 55,
            secondBarrier: { box: [3.2, 3.5, 0, 3], impulseNeedNs: 110, faceMode: "+x" },
            simDuration: 0.18, dump: true,
          }],
        ]) {
          out.stageHits.push(await runImpact(lbl, opts));
        }
      }

      out.gpuErrors = gpuErrors;
      return out;
    }, PHASE);

    fs.writeFileSync(OUT_FILE, JSON.stringify(report, null, 2) + "\n");
    console.log(`Wrote ${OUT_FILE} (gpuErrors=${report.gpuErrors.length})`);
    if (report.gpuErrors.length > 0) process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    srv.close();
  }
})();
