// SPDX-License-Identifier: Apache-2.0
// Range physics benchmark & audit suite for the WebGPU NeDO neural solver:
//   --phase table  : 120-row wall-dive matrix (4 poses: tuck, spread, head_first, feet_first
//                    x 5 speeds: 20,30,40,50,64 m/s x 3 materials: Jelly,Gummy,Rubber x 2 masses: 1.0,1.6x)
//                    + 5 default dt=1/300 r=8 clamped comparison rows
//   --phase flight : 2.0 s moving-frame flight at 20,40,50,64 m/s vs rest reference (shape diff < 6 mm)
//   --phase xpbd   : XPBD-off vs XPBD-on feel/volume/stretch/trajectory delta on drop, wall_10ms, play_20s
//   --phase slow50 : Slow-GPU (?gpuLoad=2, T5) frame time during a 50 m/s tuck wall dive (run on Metal-3)
//   --phase all    : Run table, flight, xpbd, slow50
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
const OUT_FILE = path.resolve(arg("--out", "out/range_bench.json"));
const DUMP_DIR = path.resolve(arg("--dump-dir", "out/range_dumps"));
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
            import * as protoMod from "/client/src/protocol.js";
            window.__mods = { solverMod, hubMod, protoMod };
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
    const page = await browser.newPage({ viewport: { width: 800, height: 600 } });
    page.on("console", (m) => {
      if (m.type() === "error") console.log("[browser error]", m.text());
      else if (m.text().startsWith("[PROGRESS]")) console.log(m.text());
    });
    page.on("pageerror", (e) => console.log("[pageerror]", e.message));
    await page.goto(`${baseUrl}/`, { timeout: 30000 });
    await page.waitForFunction(() => Boolean(window.__mods), null, { timeout: 15000 });

    const report = await page.evaluate(async (phase) => {
      const { solverMod, hubMod, protoMod } = window.__mods;
      const { WebGpuNedoSolver } = solverMod;
      const { WEBGPU_ADAPT_TIERS, ROOM_MIN, ROOM_MAX } = hubMod;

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
      const restPos = new Float32Array(meshBin, meshMeta.arrays.rest.byteOffset, meshMeta.arrays.rest.byteLength / 4);
      const restMass = new Float32Array(meshBin, meshMeta.arrays.vertex_mass.byteOffset, meshMeta.arrays.vertex_mass.byteLength / 4);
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
      const r1 = (v) => (Number.isFinite(v) ? Math.round(v * 10) / 10 : null);
      const pct = (xs) => {
        if (!xs.length) return null;
        const s = [...xs].sort((a, b) => a - b);
        const q = (p) => s[Math.min(s.length - 1, Math.floor(p * (s.length - 1) + 0.5))];
        return { p50: r3(q(0.5)), p95: r3(q(0.95)), p99: r3(q(0.99)), min: r3(s[0]), max: r3(s[s.length - 1]) };
      };

      async function makeDumper(filename, flushCount = 60) {
        await fetch(`/clear_dump/${filename}`, { method: "POST" });
        let buf = new Float32Array(flushCount * nVerts * 3);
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
        let cx = 0, cy = 0, cz = 0, vx = 0, vy = 0, vz = 0, ke = 0, mTot = 0;
        let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, minZ = Infinity, maxZ = -Infinity;
        for (let i = 0; i < nVerts; i++) {
          const m = restMass[i] * massScale;
          const px = pos[i * 3], py = pos[i * 3 + 1], pz = pos[i * 3 + 2];
          const vxi = vel[i * 3], vyi = vel[i * 3 + 1], vzi = vel[i * 3 + 2];
          cx += m * px; cy += m * py; cz += m * pz;
          vx += m * vxi; vy += m * vyi; vz += m * vzi;
          ke += 0.5 * m * (vxi * vxi + vyi * vyi + vzi * vzi);
          mTot += m;
          if (px < minX) minX = px; if (px > maxX) maxX = px;
          if (py < minY) minY = py; if (py > maxY) maxY = py;
          if (pz < minZ) minZ = pz; if (pz > maxZ) maxZ = pz;
        }
        return {
          mass: mTot,
          com: [cx / mTot, cy / mTot, cz / mTot],
          vcom: [vx / mTot, vy / mTot, vz / mTot],
          px: vx, py: vy, pz: vz,
          ke,
          bbox: { minX, maxX, minY, maxY, minZ, maxZ },
        };
      }

      function penaltyForceWallX(pos, wallX, bodyRadius = 0.002, bodyK = 10000.0) {
        let f = 0;
        for (let i = 0; i < nVerts; i++) {
          const gap = wallX - pos[i * 3];
          const pen = Math.max(bodyRadius - gap, 0.0);
          if (pen > 0) f += bodyK * (pen / bodyRadius) * pen;
        }
        return f;
      }

      // Apply exact proper SO(3) rotation around rest COM and place COM at (0, 1.0, 0)
      function centerAndRotate(srcPos, rotFn) {
        const info = massComAndVel(srcPos, new Float32Array(nVerts * 3), 1.0);
        const outP = new Float32Array(nVerts * 3);
        for (let i = 0; i < nVerts; i++) {
          const rx = srcPos[i * 3] - info.com[0];
          const ry = srcPos[i * 3 + 1] - info.com[1];
          const rz = srcPos[i * 3 + 2] - info.com[2];
          const [nx, ny, nz] = rotFn(rx, ry, rz);
          outP[i * 3] = nx;
          outP[i * 3 + 1] = ny + 1.0;
          outP[i * 3 + 2] = nz;
        }
        const chk = massComAndVel(outP, new Float32Array(nVerts * 3), 1.0);
        return {
          pos: outP,
          spanMm: {
            x: r1((chk.bbox.maxX - chk.bbox.minX) * 1000),
            y: r1((chk.bbox.maxY - chk.bbox.minY) * 1000),
            z: r1((chk.bbox.maxZ - chk.bbox.minZ) * 1000),
          },
          maxX: chk.bbox.maxX,
        };
      }

      // Generate physically valid, zero-inversion, self-intersection-free deformed pose via repeated
      // zero-net-force muscle impulses through the real DAT solver.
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
        s.setMaterial("jelly"); // Soft during sculpting so limbs curl cleanly without fighting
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
              // Cannonball tuck: curl arms inward & forward, knees up & forward, chin tucked
              if (Math.abs(rx) > 0.065) {
                const w = Math.min(1.0, (Math.abs(rx) - 0.065) / 0.11);
                vx = -Math.sign(rx) * 1.15 * w;
                vy = -0.25 * w;
                vz = 0.65 * w;
              }
              if (ry < -0.06) {
                const w = Math.min(1.0, (-0.06 - ry) / 0.14);
                vy = 0.95 * w;
                vz = 0.55 * w;
                vx -= Math.sign(rx) * 0.25 * w;
              }
              if (ry > 0.09) {
                const w = Math.min(1.0, (ry - 0.09) / 0.11);
                vy = -0.55 * w;
                vz = 0.35 * w;
              }
            } else if (mode === "spread") {
              // Flying-squirrel spread: arms out & up, legs wide apart
              if (Math.abs(rx) > 0.065) {
                const w = Math.min(1.0, (Math.abs(rx) - 0.065) / 0.11);
                vx = Math.sign(rx) * 0.95 * w;
                vy = 0.55 * w;
                vz = -0.15 * w;
              }
              if (ry < -0.06) {
                const w = Math.min(1.0, (-0.06 - ry) / 0.14);
                vx = Math.sign(rx) * 0.75 * w;
                vy = -0.25 * w;
                vz = -0.10 * w;
              }
            }
            dv[i * 3] = vx * 0.22;
            dv[i * 3 + 1] = vy * 0.22;
            dv[i * 3 + 2] = vz * 0.22;
            pxSum += restMass[i] * dv[i * 3];
            pySum += restMass[i] * dv[i * 3 + 1];
            pzSum += restMass[i] * dv[i * 3 + 2];
          }
          for (let i = 0; i < nVerts; i++) {
            dv[i * 3] -= pxSum / baseMass;
            dv[i * 3 + 1] -= pySum / baseMass;
            dv[i * 3 + 2] -= pzSum / baseMass;
          }
          await s.applyVelocityImpulseMorton(dv, 8.0);
          await s.stepSubsteps(1, 10, { sync: true });
        }
        const st = await s.readStateMorton();
        s.destroy();
        // Rotate belly (+z) -> +x (exact SO(3): (x,y,z) -> (z, y, -x), det=+1) so curled ball/belly faces wall!
        return centerAndRotate(st.positions, (x, y, z) => [z, y, -x]);
      }

      async function buildAllPoses() {
        const restPoseArr = new Float32Array(nVerts * 3);
        for (let i = 0; i < nVerts; i++) {
          restPoseArr[i * 3] = restPos[i * 3];
          restPoseArr[i * 3 + 1] = restPos[i * 3 + 1];
          restPoseArr[i * 3 + 2] = restPos[i * 3 + 2];
        }
        const tuck = await sculptPose("tuck");
        const spread = await sculptPose("spread");
        // Head first: +Y (head) -> +X; exact SO(3) (x, y, z) -> (y, -x, z), det=+1
        const head_first = centerAndRotate(restPoseArr, (x, y, z) => [y, -x, z]);
        // Feet first: -Y (feet) -> +X; exact SO(3) (x, y, z) -> (-y, x, z), det=+1
        const feet_first = centerAndRotate(restPoseArr, (x, y, z) => [-y, x, z]);
        return { tuck, spread, head_first, feet_first };
      }

      async function runWallDive(label, poseObj, {
        poseName, speed, material, massScale = 1.0,
        nSplit = 1, predictorDatRounds = 16, K = 10,
        frameSpeedCap = null, dump = true,
        impactWindowSec = 0.14,
      }) {
        const dtBase = 1.0 / 300.0;
        const dtSub = dtBase / nSplit;
        const approachDist = Math.max(0.15, speed * dtBase * 2.5);
        const wallX = Math.ceil((poseObj.maxX + approachDist) * 10) / 10;
        const pStart = new Float32Array(poseObj.pos);
        const vStart = new Float32Array(nVerts * 3);
        for (let i = 0; i < nVerts; i++) vStart[i * 3] = speed;

        const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
          useF16: device.features.has("shader-f16"),
          weightsFp16Bin: w16Bin,
          dt: dtSub,
          frameDt: dtSub * 5,
          gravity: 0.0,
          enableRoom: true,
          floorY: 0.0,
          ceilY: 0.0,
          roomHx: wallX,
          roomHz: 0.0,
          enableSelfContact: true,
          enableDat: true,
          comoving: true,
          frameSpeedCap,
          enableRigidRef: true,
          massScale,
          queryRadius: 0.02,
          predictorDatRounds,
          maxPairs: 262144,
        });
        s.setMaterial(material);
        s.setStateMorton(pStart, vStart);
        await s.forceDetect();

        const dumper = dump ? await makeDumper(`${label}.f32`, 60) : null;
        if (dumper) await dumper.push(pStart);

        const totalSubsteps = Math.round((approachDist / speed + impactWindowSec) / dtSub);
        const mass = baseMass * massScale;
        const keInit = 0.5 * mass * speed * speed;

        let prevPx = mass * speed;
        let peakForceN = 0;
        let peakPenForceN = 0;
        let maxDepthMm = 0;
        let minWidthMm = Infinity;
        let contactStartK = -1;
        let contactEndK = -1;
        let vPreImpact = speed;
        let reboundVx = null;
        let totalImpulseNs = 0;
        let nonFinite = 0;
        let leftWall = false;
        let postLeaveSteps = 0;
        const fHistory = [];

        for (let k = 1; k <= totalSubsteps; k++) {
          await s.stepSubsteps(1, K, { sync: true });
          const st = await s.readStateMorton();
          if (dumper) await dumper.push(st.positions);

          for (let i = 0; i < st.positions.length; i++) {
            if (!Number.isFinite(st.positions[i])) nonFinite += 1;
          }
          const m = massComAndVel(st.positions, st.velocity, massScale);
          const fWall = -(m.px - prevPx) / dtSub;
          prevPx = m.px;
          fHistory.push(fWall);

          const depthMm = Math.max(0, m.bbox.maxX - wallX) * 1000.0;
          if (depthMm > maxDepthMm) maxDepthMm = depthMm;
          const widthMm = (m.bbox.maxX - m.bbox.minX) * 1000.0;
          if (widthMm < minWidthMm) minWidthMm = widthMm;

          const pf = penaltyForceWallX(st.positions, wallX);
          if (pf > peakPenForceN) peakPenForceN = pf;

          const touchingWall = m.bbox.maxX >= wallX - 0.0025;
          if (contactStartK < 0) {
            if (touchingWall) {
              contactStartK = k;
              contactEndK = k;
            } else {
              vPreImpact = m.vcom[0];
            }
          }
          if (touchingWall) {
            contactEndK = k;
            leftWall = false;
            postLeaveSteps = 0;
          } else if (contactStartK >= 0 && !leftWall) {
            postLeaveSteps += 1;
            if (postLeaveSteps >= Math.max(3, nSplit * 2)) {
              leftWall = true;
              reboundVx = m.vcom[0];
            }
          }
          if (contactStartK >= 0) {
            if (fWall > peakForceN) peakForceN = fWall;
            totalImpulseNs += fWall * dtSub;
          }
          if (leftWall && postLeaveSteps >= Math.max(6, nSplit * 4)) {
            break;
          }
        }
        if (dumper) await dumper.flush();
        const endState = await s.readStateMorton();
        const endM = massComAndVel(endState.positions, endState.velocity, massScale);
        const endMeta = await s.readDatMeta();
        s.destroy();

        const win = Math.max(1, nSplit);
        let peakForce3msN = 0;
        let runSum = 0;
        for (let i = 0; i < fHistory.length; i++) {
          runSum += fHistory[i];
          if (i >= win) runSum -= fHistory[i - win];
          if (i >= win - 1) {
            const avg = runSum / win;
            if (avg > peakForce3msN) peakForce3msN = avg;
          }
        }
        const vAfter = reboundVx !== null ? reboundVx : endM.vcom[0];
        const contactMs = contactStartK >= 0 ? (contactEndK - contactStartK + 1) * dtSub * 1000.0 : 0;

        return {
          label,
          pose: poseName,
          speed,
          material,
          massScale,
          massKg: r3(mass),
          nSplit,
          dtSub,
          predictorDatRounds,
          K,
          wallX,
          statesDumped: fHistory.length + 1,
          vPreImpactMps: r3(vPreImpact),
          approachClamped: vPreImpact < speed * 0.98,
          peakForceN: r1(peakForceN),
          peakForce3msN: r1(peakForce3msN),
          peakPenForceN: r1(peakPenForceN),
          maxDepthMm: r3(maxDepthMm),
          minWidthMm: r1(minWidthMm),
          contactMs: r1(contactMs),
          reboundVxMps: r3(vAfter),
          restitution: r3(-vAfter / Math.max(1e-3, vPreImpact)),
          energyRatio: r3(endM.ke / Math.max(1e-6, keInit)),
          impulseNs: r3(totalImpulseNs),
          expectedImpulseNs: r3(mass * (vPreImpact - vAfter)),
          refreshes: endMeta.totalRefreshes,
          overflows: endMeta.overflowEvents,
          nonFinite,
        };
      }

      const out = {
        adapter: adapter.info ? { vendor: adapter.info.vendor, architecture: adapter.info.architecture, description: adapter.info.description } : {},
        hasF16: device.features.has("shader-f16"),
        hasTimestamp: device.features.has("timestamp-query"),
        phase,
        baseMassKg: r3(baseMass),
        dumpedRuns: [],
      };

      const poses = await buildAllPoses();
      out.poses = {
        tuck: { spanMm: poses.tuck.spanMm, maxX: r3(poses.tuck.maxX) },
        spread: { spanMm: poses.spread.spanMm, maxX: r3(poses.spread.maxX) },
        head_first: { spanMm: poses.head_first.spanMm, maxX: r3(poses.head_first.maxX) },
        feet_first: { spanMm: poses.feet_first.spanMm, maxX: r3(poses.feet_first.maxX) },
      };
      console.log(`[PROGRESS] Poses ready: ${JSON.stringify(out.poses)}`);

      // ---- PHASE TABLE: 4 poses x 5 speeds x 3 materials x 2 masses = 120 rows + 5 clamp checks ----
      if (phase === "table" || phase === "all") {
        out.wallDiveTable = [];
        out.wallDiveDefaultClampCheck = [];
        const poseNames = ["tuck", "spread", "head_first", "feet_first"];
        const speeds = [20, 30, 40, 50, 64];
        const mats = ["jelly", "gummy", "rubber"];
        const masses = [1.0, 1.6];
        const splitForSpeed = (v) => Math.max(1, Math.ceil((v / 300.0) / 0.034)); // 2, 3, 4, 5, 7

        let done = 0;
        const total = poseNames.length * masses.length * mats.length * speeds.length;
        for (const poseName of poseNames) {
          for (const massScale of masses) {
            for (const material of mats) {
              for (const speed of speeds) {
                const nSplit = splitForSpeed(speed);
                const mTag = massScale === 1.0 ? "m10" : "m16";
                const label = `dive_${poseName}_${material}_${mTag}_${speed}ms`;
                const rec = await runWallDive(label, poses[poseName], {
                  poseName, speed, material, massScale,
                  nSplit, predictorDatRounds: 16, K: 10, dump: true,
                });
                out.wallDiveTable.push(rec);
                out.dumpedRuns.push({
                  label: rec.label, wallX: rec.wallX, kind: "wall",
                  material, massScale, dtSub: rec.dtSub, pose: poseName, speed,
                });
                done += 1;
                if (done % 10 === 0 || poseName === "tuck") {
                  console.log(`[PROGRESS] [${done}/${total}] ${label} (s=${nSplit}): F=${rec.peakForceN}N F3ms=${rec.peakForce3msN}N d=${rec.maxDepthMm}mm t=${rec.contactMs}ms reb=${rec.reboundVxMps}`);
                }
              }
            }
          }
        }
        // Unsplit dt=1/300 r=8 clamp comparison on tuck Gummy 1.0x
        for (const speed of speeds) {
          const recR8 = await runWallDive(`clamp_tuck_gummy_r8_${speed}ms`, poses.tuck, {
            poseName: "tuck", speed, material: "gummy", massScale: 1.0,
            nSplit: 1, predictorDatRounds: 8, K: 10, dump: true,
          });
          out.wallDiveDefaultClampCheck.push(recR8);
          out.dumpedRuns.push({
            label: recR8.label, wallX: recR8.wallX, kind: "wall_clamp",
            material: "gummy", massScale: 1.0, dtSub: recR8.dtSub, pose: "tuck", speed,
          });
          console.log(`[PROGRESS] clamp_r8_${speed}ms: vPre=${recR8.vPreImpactMps} F=${recR8.peakForceN}N d=${recR8.maxDepthMm}mm reb=${recR8.reboundVxMps}`);
        }
      }

      // ---- PHASE FLIGHT: 2.0 s moving-frame flight at 20, 40, 50, 64 m/s vs rest ----
      if (phase === "flight" || phase === "all") {
        out.flightRuns = [];
        const nSub = 600; // 2.0 s at dt = 1/300 s
        const runFlight = async (label, vx, vy) => {
          const p0 = new Float32Array(poses.tuck.pos);
          const v0 = new Float32Array(nVerts * 3);
          for (let i = 0; i < nVerts; i++) { v0[i * 3] = vx; v0[i * 3 + 1] = vy; }
          const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
            useF16: device.features.has("shader-f16"),
            weightsFp16Bin: w16Bin,
            dt: 1 / 300,
            frameDt: 1 / 60,
            gravity: 9.81,
            enableRoom: false,
            enableSelfContact: true,
            enableDat: true,
            comoving: true,
            frameSpeedCap: null,
            enableRigidRef: true,
            queryRadius: 0.02,
          });
          s.setMaterial("gummy");
          s.setStateMorton(p0, v0);
          await s.forceDetect();
          const dumper = await makeDumper(`${label}.f32`, 60);
          await dumper.push(p0);
          const samples = {};
          const gpuMs = [];
          for (let k = 1; k <= nSub; k++) {
            const res = await s.stepSubsteps(1, 10, { sync: true, readPositions: true });
            if (res.gpuMs != null) gpuMs.push(res.gpuMs);
            await dumper.push(res.positions);
            if (k === 150 || k === 300 || k === 450 || k === 600) {
              const pos = res.positions;
              let cx = 0, cy = 0, cz = 0;
              for (let i = 0; i < nVerts; i++) {
                cx += restMass[i] * pos[i * 3];
                cy += restMass[i] * pos[i * 3 + 1];
                cz += restMass[i] * pos[i * 3 + 2];
              }
              cx /= baseMass; cy /= baseMass; cz /= baseMass;
              const rel = new Float64Array(nVerts * 3);
              for (let i = 0; i < nVerts; i++) {
                rel[i * 3] = pos[i * 3] - cx;
                rel[i * 3 + 1] = pos[i * 3 + 1] - cy;
                rel[i * 3 + 2] = pos[i * 3 + 2] - cz;
              }
              samples[k] = { rel, com: [cx, cy, cz] };
            }
          }
          await dumper.flush();
          const endMeta = await s.readDatMeta();
          s.destroy();
          return { samples, endMeta, gpuMs: pct(gpuMs) };
        };

        const shapeDiffMm = (a, b) => {
          let sumSq = 0, maxD = 0;
          for (let i = 0; i < nVerts; i++) {
            const dx = a[i * 3] - b[i * 3], dy = a[i * 3 + 1] - b[i * 3 + 1], dz = a[i * 3 + 2] - b[i * 3 + 2];
            const d2 = dx * dx + dy * dy + dz * dz;
            sumSq += d2;
            const d = Math.sqrt(d2);
            if (d > maxD) maxD = d;
          }
          return { rmsMm: r3(Math.sqrt(sumSq / nVerts) * 1000), maxMm: r3(maxD * 1000) };
        };

        console.log("[PROGRESS] Running 2.0 s moving-frame flight reference (0 m/s)...");
        const ref0 = await runFlight("flight_ref_0ms", 0, 0);
        out.dumpedRuns.push({ label: "flight_ref_0ms", wallX: null, kind: "flight", material: "gummy", massScale: 1.0, dtSub: 1 / 300 });
        for (const speed of [20, 40, 50, 64]) {
          const label = `flight_${speed}ms`;
          const r = await runFlight(label, speed, 0);
          const d05 = shapeDiffMm(r.samples[150].rel, ref0.samples[150].rel);
          const d10 = shapeDiffMm(r.samples[300].rel, ref0.samples[300].rel);
          const d20 = shapeDiffMm(r.samples[600].rel, ref0.samples[600].rel);
          const rec = {
            label, speed, durationSec: 2.0,
            distX_m: r3(r.samples[600].com[0] - ref0.samples[600].com[0]),
            expectedDistX_m: r3(speed * 2.0),
            shapeDiff_0_5s: d05, shapeDiff_1_0s: d10, shapeDiff_2_0s: d20,
            refreshes: r.endMeta.totalRefreshes,
            overflows: r.endMeta.overflowEvents,
            gpuMsSubstep: r.gpuMs,
          };
          out.flightRuns.push(rec);
          out.dumpedRuns.push({ label, wallX: null, kind: "flight", material: "gummy", massScale: 1.0, dtSub: 1 / 300 });
          console.log(`[PROGRESS] ${label}: dist=${rec.distX_m}m diff@2s rms=${d20.rmsMm}mm max=${d20.maxMm}mm ref=${rec.refreshes}`);
        }
      }

      // ---- PHASE XPBD: measure what body loses with post-substep XPBD OFF vs ON ----
      if (phase === "xpbd" || phase === "all") {
        out.xpbdDelta = [];
        const makeStand = (height, vx = 0) => {
          const p = new Float32Array(nVerts * 3);
          const v = new Float32Array(nVerts * 3);
          for (let i = 0; i < nVerts; i++) {
            p[i * 3] = restPos[i * 3];
            p[i * 3 + 1] = restPos[i * 3 + 1] - restMinY + height;
            p[i * 3 + 2] = restPos[i * 3 + 2];
            v[i * 3] = vx;
          }
          return { p, v };
        };
        const cases = [
          { name: "drop_060", start: makeStand(0.60, 0), subs: 300, mat: "gummy" },
          { name: "wall_10ms", start: makeStand(0.25, 10.0), subs: 300, mat: "gummy" },
          { name: "wall_10ms_jelly", start: makeStand(0.25, 10.0), subs: 300, mat: "jelly" },
        ];
        for (const c of cases) {
          const runOne = async (xpbdOn) => {
            const label = `xpbd_${c.name}_${xpbdOn ? "on" : "off"}`;
            const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
              useF16: device.features.has("shader-f16"),
              weightsFp16Bin: w16Bin,
              dt: 1 / 300,
              gravity: 9.81,
              enableRoom: true,
              floorY: ROOM_MIN[1], ceilY: ROOM_MAX[1], roomHx: ROOM_MAX[0], roomHz: ROOM_MAX[2],
              enableSelfContact: true, enableDat: true, comoving: true, enableRigidRef: true,
              enableXpbdUninvert: xpbdOn,
            });
            s.setMaterial(c.mat);
            s.setStateMorton(c.start.p, c.start.v);
            await s.forceDetect();
            const dumper = await makeDumper(`${label}.f32`, 60);
            await dumper.push(c.start.p);
            const traj = [];
            let peakBounceY = -Infinity, minComY = Infinity;
            for (let k = 1; k <= c.subs; k++) {
              const res = await s.stepSubsteps(1, 10, { sync: true, readPositions: true });
              await dumper.push(res.positions);
              const m = massComAndVel(res.positions, new Float32Array(nVerts * 3), 1.0);
              if (k > 80 && m.com[1] < minComY) minComY = m.com[1];
              if (k > 130 && m.com[1] > peakBounceY) peakBounceY = m.com[1];
              if (k === 120 || k === 200 || k === 300) traj.push(new Float32Array(res.positions));
            }
            await dumper.flush();
            s.destroy();
            out.dumpedRuns.push({ label, wallX: ROOM_MAX[0], kind: "xpbd", material: c.mat, massScale: 1.0, dtSub: 1 / 300 });
            return { label, traj, minComY_mm: r1(minComY * 1000), peakBounceY_mm: r1(peakBounceY * 1000) };
          };
          const rOff = await runOne(false);
          const rOn = await runOne(true);
          let maxRmsMm = 0;
          for (let j = 0; j < rOff.traj.length; j++) {
            let sq = 0;
            for (let i = 0; i < nVerts; i++) {
              const dx = rOff.traj[j][i * 3] - rOn.traj[j][i * 3];
              const dy = rOff.traj[j][i * 3 + 1] - rOn.traj[j][i * 3 + 1];
              const dz = rOff.traj[j][i * 3 + 2] - rOn.traj[j][i * 3 + 2];
              sq += dx * dx + dy * dy + dz * dz;
            }
            const rms = Math.sqrt(sq / nVerts) * 1000;
            if (rms > maxRmsMm) maxRmsMm = rms;
          }
          out.xpbdDelta.push({
            name: c.name, offLabel: rOff.label, onLabel: rOn.label,
            sampleRmsDiffMm: r3(maxRmsMm),
            offBounceMm: [rOff.minComY_mm, rOff.peakBounceY_mm],
            onBounceMm: [rOn.minComY_mm, rOn.peakBounceY_mm],
          });
          console.log(`[PROGRESS] xpbdDelta ${c.name}: rmsDiff=${r3(maxRmsMm)}mm offBounce=${rOff.minComY_mm}->${rOff.peakBounceY_mm} onBounce=${rOn.minComY_mm}->${rOn.peakBounceY_mm}`);
        }
      }

      // ---- PHASE SLOW50: Slow-GPU (gpuWorkMultiplier=2.0, T5) frame time during a 50 m/s wall hit ----
      if (phase === "slow50" || phase === "all") {
        const t5 = WEBGPU_ADAPT_TIERS[WEBGPU_ADAPT_TIERS.length - 1]; // T5 · 30Hz 10x2-10
        const runSlow50 = async (label, { nSplit = 1, adaptiveSplit = false, predictorDatRounds = 8, gpuWorkMultiplier = 2.0 }) => {
          const wallX = 2.5;
          const pStart = new Float32Array(poses.tuck.pos);
          const vStart = new Float32Array(nVerts * 3);
          for (let i = 0; i < nVerts; i++) vStart[i * 3] = 50.0;
          const s = new WebGpuNedoSolver(device, meshMeta, meshBin, w32Bin, {
            useF16: device.features.has("shader-f16"),
            weightsFp16Bin: w16Bin,
            dt: t5.dt,
            frameDt: 1 / t5.tickHz,
            gravity: 0.0,
            enableRoom: true, floorY: 0.0, ceilY: 0.0, roomHx: wallX, roomHz: 0.0,
            enableSelfContact: true, enableDat: true, comoving: true, frameSpeedCap: null,
            enableRigidRef: true,
            gpuWorkMultiplier,
            maxSubstepsPerSubmit: 1,
            minIters: t5.minIters,
            adaptScaleTol: t5.adaptScaleTol,
            adaptGradTol: t5.adaptGradTol,
            predictorDatRounds,
          });
          s.setMaterial("gummy");
          s.setStateMorton(pStart, vStart);
          await s.forceDetect();

          const frames = [];
          const nFrames = 12; // 0.40 s at 30 Hz (approach, impact, rebound, flight away)
          for (let f = 0; f < nFrames; f++) {
            const t0 = performance.now();
            let frameGpu = 0;
            let hitWallThisFrame = false;
            let frameSubs = 0;
            // Check if near wall this frame for adaptive impact split
            for (let baseSub = 0; baseSub < t5.substeps; baseSub++) {
              let curSplit = nSplit;
              if (adaptiveSplit) {
                const offX = s.frame.offset[0];
                const maxX = s._cachedPosAabb.max[0] + offX;
                const vxMax = Math.max(Math.abs(s._cachedVelStats.vmax[0] + s.frame.velocity[0]), Math.abs(s._cachedVelStats.vmin[0] + s.frame.velocity[0]));
                const nearWall = (wallX - maxX) < Math.max(0.05, vxMax * t5.dt * 2.0);
                curSplit = (nearWall && vxMax > 12.0) ? Math.min(5, Math.max(1, Math.ceil((vxMax * t5.dt) / 0.034))) : 1;
              }
              if (Math.abs(s.config.dt - t5.dt / curSplit) > 1e-7) {
                s.setConfig({ dt: t5.dt / curSplit, frameDt: 1 / t5.tickHz });
              }
              for (let ss = 0; ss < curSplit; ss++) {
                const res = await s.stepSubsteps(1, t5.iterations, { sync: true, readPositions: true });
                if (res.gpuMs != null) frameGpu += res.gpuMs;
                frameSubs += 1;
                const pos = res.positions;
                let mx = -Infinity;
                for (let i = 0; i < nVerts; i++) if (pos[i * 3] > mx) mx = pos[i * 3];
                if (mx >= wallX - 0.005) hitWallThisFrame = true;
              }
            }
            const wallMs = performance.now() - t0;
            frames.push({ frame: f, subs: frameSubs, gpuMs: r3(frameGpu), wallMs: r3(wallMs), hitWall: hitWallThisFrame });
          }
          const endMeta = await s.readDatMeta();
          s.destroy();
          const allGpu = frames.map((x) => x.gpuMs);
          const impactGpu = frames.filter((x) => x.hitWall).map((x) => x.gpuMs);
          const allWall = frames.map((x) => x.wallMs);
          const impactWall = frames.filter((x) => x.hitWall).map((x) => x.wallMs);
          return {
            label,
            tier: t5.name,
            tickBudgetMs: r3(1000 / t5.tickHz),
            gpuWorkMultiplier,
            nSplit,
            adaptiveSplit,
            predictorDatRounds,
            allFramesGpuMs: pct(allGpu),
            impactFramesGpuMs: pct(impactGpu),
            allFramesWallMs: pct(allWall),
            impactFramesWallMs: pct(impactWall),
            frames,
            refreshes: endMeta.totalRefreshes,
          };
        };
        out.slow50 = [
          await runSlow50("slow2x_T5_50ms_unsplit_r8",        { nSplit: 1, adaptiveSplit: false, predictorDatRounds: 8,  gpuWorkMultiplier: 2.0 }),
          await runSlow50("slow2x_T5_50ms_unsplit_r24",       { nSplit: 1, adaptiveSplit: false, predictorDatRounds: 24, gpuWorkMultiplier: 2.0 }),
          await runSlow50("slow2x_T5_50ms_adaptiveSplit_r16", { nSplit: 1, adaptiveSplit: true,  predictorDatRounds: 16, gpuWorkMultiplier: 2.0 }),
          await runSlow50("fast1x_T5_50ms_adaptiveSplit_r16", { nSplit: 1, adaptiveSplit: true,  predictorDatRounds: 16, gpuWorkMultiplier: 1.0 }),
        ];
        for (const r of out.slow50) {
          console.log(`[PROGRESS] ${r.label}: allGpu=${JSON.stringify(r.allFramesGpuMs)} impactGpu=${JSON.stringify(r.impactFramesGpuMs)} impactWall=${JSON.stringify(r.impactFramesWallMs)}`);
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
