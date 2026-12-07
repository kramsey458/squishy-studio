// SPDX-License-Identifier: Apache-2.0
// End-to-end verification of WebGPU solver page performance (2000x994 & 1280x720,
// Chrome & Edge, idle + grab-and-toss play), non-kicking graceful adaptation
// (iterations + render scale + quiet auto slow-mo), and real GPUDevice.lost recovery.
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

const PREVIEW_DIR = path.resolve(arg("--preview", "out/preview"));
const OUT_FILE = path.resolve(arg("--out", "out/webgpu_recovery_verify.json"));
const HEADED = arg("--headed", process.platform === "win32" ? "1" : "0") !== "0";
const CHANNELS = arg("--channels", process.platform === "win32" ? "chrome,msedge" : "chromium").split(",").filter(Boolean);

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".bin": "application/octet-stream",
  ".txt": "text/plain; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".wasm": "application/wasm",
  ".py": "text/plain; charset=utf-8",
  ".npz": "application/octet-stream",
};

function startServer() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const urlPath = (req.url || "/").split("?")[0];
      const rel = urlPath === "/" ? "webgpu.html" : urlPath.replace(/^\/+/, "");
      const fp = path.join(PREVIEW_DIR, rel);
      if (!fp.startsWith(PREVIEW_DIR) || !fs.existsSync(fp) || fs.statSync(fp).isDirectory()) {
        res.writeHead(404);
        res.end("not found");
        return;
      }
      res.writeHead(200, { "Content-Type": MIME[path.extname(fp)] || "application/octet-stream" });
      fs.createReadStream(fp).pipe(res);
    });
    srv.listen(0, "127.0.0.1", () => resolve({ srv, baseUrl: `http://127.0.0.1:${srv.address().port}` }));
  });
}

async function launchBrowser(channel, width, height) {
  const args = [
    `--window-size=${width},${height}`,
    "--autoplay-policy=no-user-gesture-required",
  ];
  if (process.platform === "darwin") {
    args.push("--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu");
  } else if (!HEADED) {
    args.push("--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu");
  }
  const opts = { headless: !HEADED, args };
  if (channel !== "chromium") opts.channel = channel;
  return chromium.launch(opts);
}

async function runPlaySession(baseUrl, { channel, width, height, playSec = 14 }) {
  const browser = await launchBrowser(channel, width, height);
  const consoleErrors = [];
  try {
    const ctx = await browser.newContext({ viewport: { width, height } });
    const page = await ctx.newPage();
    page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); console.error("[console.error]", m.text()); } });
    page.on("pageerror", (e) => { consoleErrors.push(e.message); console.error("[pageerror]", e.message); });

    await page.goto(`${baseUrl}/webgpu.html`, { timeout: 30000 });
    await page.waitForFunction(() => window.__squishyWebGpu?.readyMs != null || window.__squishyWebGpu?.fatal != null, null, { timeout: 30000 });

    // Wait 4s to settle adaptation tier at idle
    await page.waitForTimeout(4000);
    const idleSnap = await page.evaluate(() => {
      const w = window.__squishyWebGpu;
      const p = w.workerPerf || {};
      const c = document.getElementById("viewport");
      return {
        adapter: w.adapterName,
        useF16: w.useF16,
        nnBm: p.nn_bm,
        canvasPx: c ? [c.width, c.height] : null,
        tier: p.adapt_tier_name,
        rt: p.realtime_ratio,
        tps: p.ticks_per_s,
        p50: p.tick_ms_p50,
        p95: p.tick_ms_p95,
        gpu50: p.gpu_ms_p50,
        gpu95: p.gpu_ms_p95,
        renderScale: w.renderScale,
        fps: w.rafFps,
      };
    });

    // Clear perfHistory before active grab-and-toss play so play stats reflect play cleanly
    await page.evaluate(() => { window.__squishyWebGpu.perfHistory.length = 0; });

    const targets = [
      [Math.round(width * 0.88), Math.round(height * 0.25)],
      [Math.round(width * 0.12), Math.round(height * 0.22)],
      [Math.round(width * 0.50), Math.round(height * 0.12)],
      [Math.round(width * 0.85), Math.round(height * 0.78)],
      [Math.round(width * 0.15), Math.round(height * 0.75)],
    ];
    const t0 = Date.now();
    let tossIdx = 0;
    while ((Date.now() - t0) / 1000 < playSec) {
      const sx = Math.round(width * (0.45 + 0.1 * ((tossIdx % 3) - 1)));
      const sy = Math.round(height * 0.54);
      const [tx, ty] = targets[tossIdx % targets.length];
      tossIdx += 1;
      await page.mouse.move(sx, sy);
      await page.mouse.down({ button: "left" });
      for (let k = 1; k <= 8; k++) {
        await page.mouse.move(Math.round(sx + (tx - sx) * (k / 8)), Math.round(sy + (ty - sy) * (k / 8)));
        await page.waitForTimeout(16);
      }
      await page.mouse.up({ button: "left" });
      await page.waitForTimeout(550);
    }

    const playStats = await page.evaluate(() => {
      const w = window.__squishyWebGpu;
      const h = w.perfHistory || [];
      const med = (arr) => {
        if (!arr.length) return null;
        const s = [...arr].sort((a, b) => a - b);
        return s[Math.floor(s.length / 2)];
      };
      const r2 = (v) => (v != null && Number.isFinite(v) ? Math.round(v * 100) / 100 : null);
      return {
        windows: h.length,
        rtMean: r2(h.length ? h.reduce((a, x) => a + x.realtime_ratio, 0) / h.length : null),
        rtMin: r2(h.length ? Math.min(...h.map((x) => x.realtime_ratio)) : null),
        tpsMean: r2(h.length ? h.reduce((a, x) => a + x.ticks_per_s, 0) / h.length : null),
        tickP50: r2(med(h.map((x) => x.tick_ms_p50))),
        tickP95: r2(med(h.map((x) => x.tick_ms_p95))),
        gpuP50: r2(med(h.filter((x) => x.gpu_ms_p50 != null).map((x) => x.gpu_ms_p50))),
        gpuP95: r2(med(h.filter((x) => x.gpu_ms_p95 != null).map((x) => x.gpu_ms_p95))),
        lastTier: h.length ? h[h.length - 1].adapt_tier_name : null,
        tiersSeen: [...new Set(h.map((x) => x.adapt_tier_name))],
        renderScale: w.renderScale,
        autoSlowMo: w.autoSlowMo,
        tooSlowShown: w.tooSlowShown,
        fps: w.rafFps,
        currentFrame: window.__squishy?.getMetrics?.()?.currentFrame || 0,
      };
    });

    return {
      channel, width, height, tossCount: tossIdx,
      idle: idleSnap,
      play: playStats,
      consoleErrors,
      pass: !playStats.tooSlowShown && consoleErrors.length === 0 && playStats.currentFrame > 50,
    };
  } finally {
    await browser.close();
  }
}

async function runAdaptAndDeviceLoss(baseUrl, channel) {
  const browser = await launchBrowser(channel, 1280, 720);
  const consoleErrors = [];
  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 } });
    const page = await ctx.newPage();
    page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); console.error("[console.error]", m.text()); } });
    page.on("pageerror", (e) => { consoleErrors.push(e.message); console.error("[pageerror]", e.message); });

    await page.goto(`${baseUrl}/webgpu.html`, { timeout: 30000 });
    await page.waitForFunction(() => window.__squishyWebGpu?.readyMs != null, null, { timeout: 30000 });
    await page.waitForTimeout(2500);

    // 1) Adapt rule under heavy GPU load: verify steps down (renderScale < 1, autoSlowMo active, NO kickout!)
    await page.evaluate(() => window.__squishyWebGpu.setGpuWorkMultiplier(10.0));
    await page.waitForTimeout(6500);
    const underLoad = await page.evaluate(() => {
      const w = window.__squishyWebGpu;
      const p = w.workerPerf || {};
      const pill = document.getElementById("webgpu-auto-slowmo");
      const c = document.getElementById("viewport");
      return {
        tierId: p.adapt_tier,
        tierName: p.adapt_tier_name,
        renderScale: w.renderScale,
        canvasPx: c ? [c.width, c.height] : null,
        autoSlowMo: w.autoSlowMo,
        pillVisible: pill ? !pill.classList.contains("hidden") : false,
        tooSlowShown: w.tooSlowShown,
        frameA: window.__squishy?.getMetrics?.()?.currentFrame || 0,
      };
    });
    await page.waitForTimeout(1500);
    const frameB = await page.evaluate(() => window.__squishy?.getMetrics?.()?.currentFrame || 0);
    underLoad.stillTicking = frameB > underLoad.frameA;

    // Remove synthetic load and verify automatic step-up recovery
    await page.evaluate(() => window.__squishyWebGpu.setGpuWorkMultiplier(1.0));
    await page.waitForTimeout(10000);
    const afterUnload = await page.evaluate(() => {
      const w = window.__squishyWebGpu;
      const p = w.workerPerf || {};
      return {
        tierId: p.adapt_tier,
        tierName: p.adapt_tier_name,
        renderScale: w.renderScale,
        autoSlowMo: w.autoSlowMo,
      };
    });

    // 2) Real WebGPU GPUDevice.lost recovery test (calls actual device.destroy() in worker!)
    const frameBeforeLoss = await page.evaluate(() => window.__squishy?.getMetrics?.()?.currentFrame || 0);
    await page.evaluate(() => window.__squishyWebGpu.simulateDeviceLoss());
    await page.waitForFunction(
      () => window.__squishyWebGpu.deviceRecoveredCount >= 1 && !window.__squishyWebGpu.deviceLostShown,
      null,
      { timeout: 20000 }
    );
    await page.waitForTimeout(1800);
    const afterRecovery = await page.evaluate(() => {
      const w = window.__squishyWebGpu;
      const p = w.workerPerf || {};
      return {
        deviceLostCount: w.deviceLostCount,
        deviceRecoveredCount: w.deviceRecoveredCount,
        deviceLostShown: w.deviceLostShown,
        fatal: w.fatal,
        frameAfter: window.__squishy?.getMetrics?.()?.currentFrame || 0,
        tierName: p.adapt_tier_name,
        rt: p.realtime_ratio != null ? Number(p.realtime_ratio.toFixed(2)) : null,
      };
    });
    afterRecovery.framesAdvanced = afterRecovery.frameAfter - frameBeforeLoss;

    const pass =
      underLoad.tierId >= 2 &&
      underLoad.renderScale < 1.0 &&
      underLoad.canvasPx && underLoad.canvasPx[0] < 1280 &&
      !underLoad.tooSlowShown &&
      underLoad.stillTicking &&
      afterUnload.tierId < underLoad.tierId &&
      afterRecovery.deviceLostCount >= 1 &&
      afterRecovery.deviceRecoveredCount >= 1 &&
      !afterRecovery.deviceLostShown &&
      afterRecovery.framesAdvanced >= 15 &&
      consoleErrors.length === 0;

    return { channel, underLoad, afterUnload, afterRecovery, consoleErrors, pass };
  } finally {
    await browser.close();
  }
}

(async () => {
  const { srv, baseUrl } = await startServer();
  try {
    const report = { platform: process.platform, headed: HEADED, sessions: [], adaptAndRecovery: null };
    for (const ch of CHANNELS) {
      for (const [w, h] of [[2000, 994], [1280, 720]]) {
        console.log(`[PROGRESS] Running ${ch} ${w}x${h} play test...`);
        const r = await runPlaySession(baseUrl, { channel: ch, width: w, height: h, playSec: 12 });
        report.sessions.push(r);
        console.log(
          `[PROGRESS] ${ch} ${w}x${h}: tier=${r.play.lastTier} rt=${r.play.rtMean}x (min ${r.play.rtMin}x) ` +
          `tick=${r.play.tickP50}/${r.play.tickP95}ms gpu=${r.play.gpuP50}/${r.play.gpuP95}ms ` +
          `scale=${r.play.renderScale} fps=${r.play.fps} tooSlow=${r.play.tooSlowShown} errs=${r.consoleErrors.length}`
        );
      }
    }
    const primaryChannel = CHANNELS[0];
    console.log(`[PROGRESS] Running adapt & real device-loss recovery test on ${primaryChannel}...`);
    report.adaptAndRecovery = await runAdaptAndDeviceLoss(baseUrl, primaryChannel);
    console.log("[PROGRESS] adaptAndRecovery:", JSON.stringify(report.adaptAndRecovery));

    report.allPass = report.sessions.every((s) => s.pass) && report.adaptAndRecovery.pass;
    fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true });
    fs.writeFileSync(OUT_FILE, JSON.stringify(report, null, 2) + "\n");
    console.log(`Wrote ${OUT_FILE} (allPass=${report.allPass})`);
    if (!report.allPass) process.exitCode = 1;
  } finally {
    srv.close();
  }
})();
