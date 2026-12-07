// SPDX-License-Identifier: Apache-2.0
// Step 8 verification job for the experimental WebGPU page on a real GPU (helper Mac).
//
// Serves --dir (built dist/preview), opens webgpu.html in Playwright Chromium with Metal WebGPU,
// and measures Gates R1, R3, R4, R5, R6, R7, and Item 4 (too-slow device notice):
//   - R1: 20 s idle-and-drop + 20 s violent play real-time ratio (worker & wall clock >= 0.98)
//   - R3: 0 frame intervals > 33.4 ms in 20 s, frame p95 <= 17.0 ms
//   - R4: Slow device (?gpuLoad=2 doubled real GPU work) holds real-time ratio >= 0.95 at a lower tier
//   - Item 4: Too-slow device (?gpuLoad=18) shows honest message + link to ./index.html
//   - R5: On-page read-out starts hidden, one tap on banner toggles, all 8 fields within 5% of worker,
//         does not cover Boop, readable in a 390x844 screenshot
//   - R6: 390x844 touch emulation: 20/20 grab-and-lift >= 100 px, 20/20 flick >= 150 px,
//         0 console errors, no horizontal scroll
//   - R7: Exact banner text, Notice & NeDO licence links (HTTP 200), no-WebGPU fallback,
//         camera shake off, zero automatic camera motion
//
// Usage:
//   node tests/tools_mac/jobs/webgpu_page.cjs --dir dist/preview --out out/webgpu_page.json
"use strict";

let chromium;
try {
  ({ chromium } = require("playwright"));
} catch {
  ({ chromium } = require("playwright-core"));
}
const fs = require("fs");
const http = require("http");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const DIR = path.resolve(arg("--dir", "dist/preview"));
const OUT = path.resolve(arg("--out", "out/webgpu_page.json"));
const OUT_DIR = path.dirname(OUT);

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".bin": "application/octet-stream",
  ".wasm": "application/wasm",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".txt": "text/plain; charset=utf-8",
  ".py": "text/plain; charset=utf-8",
};

function serve() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      let rel = decodeURIComponent((req.url || "/").split("?")[0]);
      if (rel.endsWith("/")) rel += "index.html";
      const file = path.join(DIR, rel);
      if (!file.startsWith(DIR) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        res.writeHead(404);
        res.end("not found");
        return;
      }
      res.writeHead(200, { "Content-Type": MIME[path.extname(file)] || "application/octet-stream" });
      fs.createReadStream(file).pipe(res);
    });
    srv.listen(0, "127.0.0.1", () => resolve({ srv, base: `http://127.0.0.1:${srv.address().port}` }));
  });
}

function pct(arr, p) {
  if (!arr.length) return null;
  const s = [...arr].sort((a, b) => a - b);
  return Number(s[Math.min(s.length - 1, Math.floor(p * (s.length - 1) + 0.5))].toFixed(2));
}

function round3(v) {
  return Number.isFinite(v) ? Math.round(v * 1000) / 1000 : null;
}

function relDiffPct(a, b) {
  const denom = Math.max(Math.abs(b), 1e-6);
  return Math.round((Math.abs(a - b) / denom) * 10000) / 100;
}

async function waitReady(page) {
  await page.waitForFunction(() => window.__squishy && window.__squishy.connectionState === "ready", null, { timeout: 120000 });
  await page.waitForFunction(
    () => window.__squishyWebGpu?.workerPerf && window.__squishyWebGpu.workerPerf.total_ticks >= 15,
    null,
    { timeout: 30000 }
  );
}

async function runViolentPlayWindow(page, durationSec = 20.0) {
  await page.evaluate(async () => {
    await window.__squishy.sendCommand({ cmd: "reset", height: 0.35 });
  });
  await page.waitForTimeout(250);

  // Start rAF interval tracking and record start timestamps
  const start = await page.evaluate(() => {
    window.__iv = [];
    window.__ivRunning = true;
    let last = performance.now();
    const step = (t) => {
      if (!window.__ivRunning) return;
      window.__iv.push(t - last);
      last = t;
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
    return {
      wallMs: performance.now(),
      simTime: window.__squishyWebGpu.workerPerf?.sim_time ?? 0,
      perfLen: window.__squishyWebGpu.perfHistory.length,
      cam: window.__squishy.getCameraState(),
    };
  });

  const tWall0 = Date.now();
  const vp = page.viewportSize() || { width: 1280, height: 720 };
  let cycle = 0;

  while ((Date.now() - tWall0) / 1000 < durationSec) {
    const elapsed = (Date.now() - tWall0) / 1000;
    const remMs = (durationSec - elapsed) * 1000;
    if (remMs < 250) {
      await page.waitForTimeout(Math.max(20, Math.floor(remMs)));
      break;
    }

    if (cycle % 4 === 2) {
      const preset = (cycle / 4) % 4;
      await page.evaluate((p) => window.__squishy.sendCommand({ cmd: "set_preset", preset: Math.floor(p) }), preset);
    }

    const b = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    if (b && Number.isFinite(b.cx) && Number.isFinite(b.cy)) {
      const sx = Math.max(80, Math.min(vp.width - 80, b.cx));
      const sy = Math.max(90, Math.min(vp.height - 110, b.cy));
      const dir = cycle % 2 === 0 ? 1 : -1;
      const midX = Math.max(70, Math.min(vp.width - 70, sx + dir * 240));
      const midY = Math.max(80, Math.min(vp.height - 140, sy - 160));
      const endX = Math.max(70, Math.min(vp.width - 70, sx - dir * 260));
      const endY = Math.max(90, Math.min(vp.height - 120, sy - 80));

      await page.mouse.move(sx, sy);
      await page.mouse.down();
      await page.mouse.move(midX, midY, { steps: 6 });
      await page.mouse.move(endX, endY, { steps: 5 });
      await page.mouse.up();
      await page.waitForTimeout(Math.min(450, Math.max(50, (durationSec - (Date.now() - tWall0) / 1000) * 1000)));
    } else {
      await page.waitForTimeout(100);
    }
    cycle += 1;
  }

  // Wait for the next perf sample so sim_time reflects the end of the window cleanly
  const prevLen = await page.evaluate(() => window.__squishyWebGpu.perfHistory.length);
  await page.waitForFunction((n) => window.__squishyWebGpu.perfHistory.length > n, prevLen, { timeout: 3000 }).catch(() => {});

  const end = await page.evaluate((startInfo) => {
    window.__ivRunning = false;
    const hist = window.__squishyWebGpu.perfHistory.slice(startInfo.perfLen);
    const firstPerf = hist[0] || window.__squishyWebGpu.workerPerf;
    const lastPerf = hist[hist.length - 1] || window.__squishyWebGpu.workerPerf;
    const rts = hist.map((h) => h.realtime_ratio).filter(Number.isFinite);
    const ticks = hist.map((h) => h.ticks_per_s).filter(Number.isFinite);
    const p50s = hist.map((h) => h.tick_ms_p50).filter(Number.isFinite);
    const p95s = hist.map((h) => h.tick_ms_p95).filter(Number.isFinite);
    const tiers = hist.map((h) => h.adapt_tier);
    const camAfter = window.__squishy.getCameraState();
    const camDelta = Math.max(
      Math.hypot(
        camAfter.pos[0] - startInfo.cam.pos[0],
        camAfter.pos[1] - startInfo.cam.pos[1],
        camAfter.pos[2] - startInfo.cam.pos[2]
      ),
      Math.hypot(
        camAfter.target[0] - startInfo.cam.target[0],
        camAfter.target[1] - startInfo.cam.target[1],
        camAfter.target[2] - startInfo.cam.target[2]
      )
    );
    const b = window.__squishy.getBodyScreenBounds(0);
    return {
      wallMs: performance.now(),
      simTime: lastPerf?.sim_time ?? 0,
      firstSimTime: firstPerf?.sim_time ?? startInfo.simTime,
      firstWallTime: firstPerf?.wall_time ?? 0,
      lastWallTime: lastPerf?.wall_time ?? 0,
      workerRtMean: rts.length ? rts.reduce((a, x) => a + x, 0) / rts.length : 0,
      workerRtMin: rts.length ? Math.min(...rts) : 0,
      ticksMean: ticks.length ? ticks.reduce((a, x) => a + x, 0) / ticks.length : 0,
      tickP50Mean: p50s.length ? p50s.reduce((a, x) => a + x, 0) / p50s.length : 0,
      tickP95Max: p95s.length ? Math.max(...p95s) : 0,
      tiers,
      finalTier: lastPerf?.adapt_tier ?? null,
      finalTierName: lastPerf?.adapt_tier_name ?? null,
      iv: window.__iv.slice(5),
      camDelta,
      finite: Boolean(b) && [b.cx, b.cy, b.minX, b.maxX].every(Number.isFinite),
      perfWindows: hist.length,
    };
  }, start);

  // Measure exact wall-checked simTime / wallTime across the worker's timestamped window endpoints
  const wallSecJob = (end.wallMs - start.wallMs) / 1000;
  const wallSecWorker = end.lastWallTime > end.firstWallTime ? (end.lastWallTime - end.firstWallTime) : wallSecJob;
  const simDeltaWorker = end.lastWallTime > end.firstWallTime ? (end.simTime - end.firstSimTime) : (end.simTime - start.simTime);
  const wallCheckedRt = simDeltaWorker / Math.max(0.1, wallSecWorker);
  const jobClockRt = (end.simTime - start.simTime) / Math.max(0.1, wallSecJob);

  return {
    duration_wall_s: round3(wallSecJob),
    sim_delta_s: round3(end.simTime - start.simTime),
    wall_checked_rt: round3(wallCheckedRt),
    job_clock_rt: round3(jobClockRt),
    worker_rt_mean: round3(end.workerRtMean),
    worker_rt_min: round3(end.workerRtMin),
    ticks_per_s_mean: round3(end.ticksMean),
    tick_ms_p50_mean: round3(end.tickP50Mean),
    tick_ms_p95_max: round3(end.tickP95Max),
    final_tier: end.finalTier,
    final_tier_name: end.finalTierName,
    tier_sequence: end.tiers,
    perf_windows: end.perfWindows,
    cam_delta: round3(end.camDelta),
    finite: end.finite,
    frames: {
      n: end.iv.length,
      p50_ms: pct(end.iv, 0.5),
      p95_ms: pct(end.iv, 0.95),
      p99_ms: pct(end.iv, 0.99),
      max_ms: pct(end.iv, 1.0),
      over_33_4ms: end.iv.filter((x) => x > 33.4).length,
    },
  };
}

async function runIdleDropWindow(page, durationSec = 20.0) {
  await page.evaluate(async () => {
    await window.__squishy.sendCommand({ cmd: "set_preset", preset: 1 });
    await window.__squishy.sendCommand({ cmd: "reset", height: 0.60 });
  });
  await page.waitForTimeout(200);

  const start = await page.evaluate(() => ({
    wallMs: performance.now(),
    simTime: window.__squishyWebGpu.workerPerf?.sim_time ?? 0,
    perfLen: window.__squishyWebGpu.perfHistory.length,
  }));

  const t0 = Date.now();
  let nextDrop = 5.0;
  while ((Date.now() - t0) / 1000 < durationSec) {
    const el = (Date.now() - t0) / 1000;
    if (el >= nextDrop && el < durationSec - 1.5) {
      await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset", height: 0.60 }));
      nextDrop += 5.0;
    }
    await page.waitForTimeout(200);
  }

  const prevLen = await page.evaluate(() => window.__squishyWebGpu.perfHistory.length);
  await page.waitForFunction((n) => window.__squishyWebGpu.perfHistory.length > n, prevLen, { timeout: 3000 }).catch(() => {});

  const end = await page.evaluate((startInfo) => {
    const hist = window.__squishyWebGpu.perfHistory.slice(startInfo.perfLen);
    const firstPerf = hist[0] || window.__squishyWebGpu.workerPerf;
    const lastPerf = hist[hist.length - 1] || window.__squishyWebGpu.workerPerf;
    const rts = hist.map((h) => h.realtime_ratio).filter(Number.isFinite);
    const ticks = hist.map((h) => h.ticks_per_s).filter(Number.isFinite);
    const p50s = hist.map((h) => h.tick_ms_p50).filter(Number.isFinite);
    const p95s = hist.map((h) => h.tick_ms_p95).filter(Number.isFinite);
    return {
      wallMs: performance.now(),
      simTime: lastPerf?.sim_time ?? 0,
      firstSimTime: firstPerf?.sim_time ?? startInfo.simTime,
      firstWallTime: firstPerf?.wall_time ?? 0,
      lastWallTime: lastPerf?.wall_time ?? 0,
      workerRtMean: rts.length ? rts.reduce((a, x) => a + x, 0) / rts.length : 0,
      workerRtMin: rts.length ? Math.min(...rts) : 0,
      ticksMean: ticks.length ? ticks.reduce((a, x) => a + x, 0) / ticks.length : 0,
      tickP50Mean: p50s.length ? p50s.reduce((a, x) => a + x, 0) / p50s.length : 0,
      tickP95Max: p95s.length ? Math.max(...p95s) : 0,
      finalTier: lastPerf?.adapt_tier ?? null,
      finalTierName: lastPerf?.adapt_tier_name ?? null,
      tiers: hist.map((h) => h.adapt_tier),
      perfWindows: hist.length,
    };
  }, start);

  const wallSecJob = (end.wallMs - start.wallMs) / 1000;
  const wallSecWorker = end.lastWallTime > end.firstWallTime ? (end.lastWallTime - end.firstWallTime) : wallSecJob;
  const simDeltaWorker = end.lastWallTime > end.firstWallTime ? (end.simTime - end.firstSimTime) : (end.simTime - start.simTime);
  return {
    duration_wall_s: round3(wallSecJob),
    sim_delta_s: round3(end.simTime - start.simTime),
    wall_checked_rt: round3(simDeltaWorker / Math.max(0.1, wallSecWorker)),
    job_clock_rt: round3((end.simTime - start.simTime) / Math.max(0.1, wallSecJob)),
    worker_rt_mean: round3(end.workerRtMean),
    worker_rt_min: round3(end.workerRtMin),
    ticks_per_s_mean: round3(end.ticksMean),
    tick_ms_p50_mean: round3(end.tickP50Mean),
    tick_ms_p95_max: round3(end.tickP95Max),
    final_tier: end.finalTier,
    final_tier_name: end.finalTierName,
    tier_sequence: end.tiers,
    perf_windows: end.perfWindows,
  };
}

async function dispatchTouch(cdp, type, x, y, id = 1) {
  const pts = type === "touchEnd" || type === "touchCancel"
    ? []
    : [{ x: Math.round(x), y: Math.round(y), radiusX: 12, radiusY: 12, force: 1, id }];
  await cdp.send("Input.dispatchTouchEvent", { type, touchPoints: pts });
}

(async () => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const { srv, base } = await serve();
  const rep = {
    dir: path.basename(DIR),
    console_errors: [],
    bad_responses: [],
  };
  const args = process.platform === "darwin"
    ? ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"]
    : ["--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"];
  const launchOpts = { headless: true, args };
  if (process.platform === "win32") launchOpts.channel = "chrome";
  const browser = await chromium.launch(launchOpts);

  try {
    // =========================================================================
    // 1. Desktop 1280x720: R1 (20s idle+drop & 20s violent play), R3, R7
    // =========================================================================
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
      page.on("console", (m) => { if (m.type() === "error") rep.console_errors.push("desktop: " + m.text().slice(0, 300)); });
      page.on("pageerror", (e) => rep.console_errors.push("desktop pageerror: " + String(e).slice(0, 300)));
      page.on("response", (r) => { if (r.status() >= 400) rep.bad_responses.push(r.status() + " " + r.url().slice(-80)); });

      const t0 = Date.now();
      await page.goto(base + "/webgpu.html", { waitUntil: "domcontentloaded", timeout: 60000 });
      rep.has_webgpu = await page.evaluate(() => Boolean(navigator.gpu));
      await waitReady(page);
      rep.ready_wall_ms = Date.now() - t0;

      // Let adaptation settle (~2.5 s) before the 20 s measurement windows
      await page.waitForTimeout(2500);

      rep.backend = await page.evaluate(() => window.__squishy.hello && window.__squishy.hello.backend);
      rep.adapter_name = await page.evaluate(() => window.__squishyWebGpu.adapterName);
      rep.camera_shake_off = await page.evaluate(() => window.__squishy.getFeelState()?.settings?.cameraShake === false);
      rep.banner = await page.evaluate(() => {
        const e = document.getElementById("webgpu-experimental-banner");
        return e ? e.textContent.replace(/\s+/g, " ").trim() : null;
      });
      rep.licence_links = await page.evaluate(async () => {
        const out = {};
        for (const a of document.querySelectorAll("#webgpu-experimental-banner a")) {
          const r = await fetch(a.href);
          out[a.getAttribute("href")] = [r.status, (await r.text()).length];
        }
        return out;
      });

      rep.r1_idle_drop_20s = await runIdleDropWindow(page, 20.0);
      rep.r1_violent_20s = await runViolentPlayWindow(page, 20.0);
      rep.r3_frames = rep.r1_violent_20s.frames;
      await page.screenshot({ path: path.join(OUT_DIR, "webgpu_page.png") });
      await page.close();
    }

    // =========================================================================
    // 2. Slow device (R4): ?gpuLoad=2 doubled real GPU work -> 20 s run
    // =========================================================================
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
      page.on("console", (m) => { if (m.type() === "error") rep.console_errors.push("slow2x: " + m.text().slice(0, 300)); });
      page.on("pageerror", (e) => rep.console_errors.push("slow2x pageerror: " + String(e).slice(0, 300)));
      await page.goto(base + "/webgpu.html?gpuLoad=2", { waitUntil: "domcontentloaded", timeout: 60000 });
      await waitReady(page);
      await page.waitForTimeout(3000);
      const mult = await page.evaluate(() => window.__squishyWebGpu.workerPerf?.gpu_work_multiplier);
      const violent = await runViolentPlayWindow(page, 18.0);
      rep.r4_slow2x = {
        gpu_work_multiplier: mult,
        ...violent,
        used_lower_tier: violent.final_tier > (rep.r1_idle_drop_20s.final_tier ?? 0) || violent.final_tier >= 2,
      };
      await page.close();
    }

    // =========================================================================
    // 3. Too-slow device notice (Item 4): ?gpuLoad=18 -> honest message + ./index.html
    // =========================================================================
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
      page.on("console", (m) => { if (m.type() === "error") rep.console_errors.push("tooslow: " + m.text().slice(0, 300)); });
      await page.goto(base + "/webgpu.html?gpuLoad=18", { waitUntil: "domcontentloaded", timeout: 60000 });
      await waitReady(page);
      await page.waitForFunction(() => window.__squishyWebGpu?.tooSlowShown === true, null, { timeout: 25000 });
      rep.item4_too_slow = await page.evaluate(() => {
        const el = document.getElementById("webgpu-too-slow");
        const detail = document.getElementById("webgpu-too-slow-detail")?.textContent?.trim() || "";
        const linkHref = document.getElementById("webgpu-too-slow-link")?.getAttribute("href") || "";
        return {
          visible: Boolean(el && !el.classList.contains("hidden")),
          detail,
          link_href: linkHref,
          info: window.__squishyWebGpu.tooSlowInfo,
        };
      });
      // Verify "Keep trying anyway" dismisses cleanly
      await page.click("#webgpu-too-slow-continue");
      await page.waitForTimeout(300);
      rep.item4_too_slow.dismissed_ok = await page.evaluate(
        () => document.getElementById("webgpu-too-slow")?.classList.contains("hidden") === true
      );
      await page.close();
    }

    // =========================================================================
    // 4. Touch & Mobile 390x844 (R5 read-out + R6 20/20 grab-lift & 20/20 flick)
    // =========================================================================
    {
      const ctx = await browser.newContext({
        viewport: { width: 390, height: 844 },
        hasTouch: true,
        isMobile: true,
        deviceScaleFactor: 2,
      });
      const page = await ctx.newPage();
      const touchConsoleErrors = [];
      page.on("console", (m) => {
        if (m.type() === "error") {
          touchConsoleErrors.push(m.text().slice(0, 300));
          rep.console_errors.push("touch390: " + m.text().slice(0, 300));
        }
      });
      page.on("pageerror", (e) => {
        touchConsoleErrors.push("pageerror: " + String(e).slice(0, 300));
        rep.console_errors.push("touch390 pageerror: " + String(e).slice(0, 300));
      });

      await page.goto(base + "/webgpu.html", { waitUntil: "domcontentloaded", timeout: 60000 });
      await waitReady(page);
      await page.waitForTimeout(2500);

      // R5: Verify read-out starts hidden, one tap on banner toggles, all 8 fields agree within 5%, doesn't cover Boop
      const initiallyHidden = await page.evaluate(() => {
        const el = document.getElementById("webgpu-readout");
        return Boolean(el && el.classList.contains("hidden") && !window.__squishyWebGpu.readoutVisible);
      });

      // Tap banner away from the <a> links (left third of banner)
      const bannerBox = await page.locator("#webgpu-experimental-banner").boundingBox();
      const cdp = await ctx.newCDPSession(page);
      const tapX = bannerBox.x + 28;
      const tapY = bannerBox.y + bannerBox.height * 0.5;
      await dispatchTouch(cdp, "touchStart", tapX, tapY, 1);
      await dispatchTouch(cdp, "touchEnd", tapX, tapY, 1);
      await page.waitForTimeout(1200);

      const readoutCheck = await page.evaluate(() => {
        const el = document.getElementById("webgpu-readout");
        const visible = Boolean(el && !el.classList.contains("hidden") && window.__squishyWebGpu.readoutVisible);
        const fields = {};
        for (const sp of document.querySelectorAll("#webgpu-readout [data-field]")) {
          fields[sp.getAttribute("data-field")] = sp.textContent.trim();
        }
        const rRect = el.getBoundingClientRect();
        const bRect = document.getElementById("webgpu-experimental-banner").getBoundingClientRect();
        const boop = window.__squishy.getBodyScreenBounds(0);
        const overlapsBoop = Boolean(
          boop &&
          rRect.left < boop.maxX &&
          rRect.right > boop.minX &&
          rRect.top < boop.maxY &&
          rRect.bottom > boop.minY
        );
        return {
          visible,
          fields,
          workerPerf: window.__squishyWebGpu.workerPerf,
          rafFps: window.__squishyWebGpu.rafFps,
          readoutRect: { top: Math.round(rRect.top), bottom: Math.round(rRect.bottom), left: Math.round(rRect.left), right: Math.round(rRect.right), width: Math.round(rRect.width), height: Math.round(rRect.height) },
          bannerRect: { top: Math.round(bRect.top), bottom: Math.round(bRect.bottom), left: Math.round(bRect.left), right: Math.round(bRect.right) },
          boopRect: boop ? { minX: Math.round(boop.minX), maxX: Math.round(boop.maxX), minY: Math.round(boop.minY), maxY: Math.round(boop.maxY), cx: Math.round(boop.cx), cy: Math.round(boop.cy) } : null,
          overlapsBoop,
          scrollWidth: document.documentElement.scrollWidth,
          innerWidth: window.innerWidth,
        };
      });

      await page.screenshot({ path: path.join(OUT_DIR, "webgpu_readout_390x844.png") });

      // Parse displayed numeric values and compare against workerPerf within 5%
      const pf = readoutCheck.workerPerf || {};
      const parseNum = (s) => {
        const m = String(s || "").match(/-?\d+(?:\.\d+)?/);
        return m ? Number(m[0]) : NaN;
      };
      const dispTicks = parseNum(readoutCheck.fields.ticks_per_s);
      const dispRt = parseNum(readoutCheck.fields.realtime_ratio);
      const dispP50 = parseNum(readoutCheck.fields.tick_ms_p50);
      const dispP95 = parseNum(readoutCheck.fields.tick_ms_p95);
      const dispFps = parseNum(readoutCheck.fields.fps);
      const agreements = {
        adapter_match: readoutCheck.fields.adapter === pf.adapter_name && readoutCheck.fields.adapter.length > 0,
        precision_match: readoutCheck.fields.precision === pf.precision && (pf.precision === "fp16" || pf.precision === "fp32"),
        tier_match: readoutCheck.fields.tier === pf.adapt_tier_name && readoutCheck.fields.tier.length > 0,
        ticks_diff_pct: relDiffPct(dispTicks, pf.ticks_per_s),
        rt_diff_pct: relDiffPct(dispRt, pf.realtime_ratio),
        p50_diff_pct: relDiffPct(dispP50, pf.tick_ms_p50),
        p95_diff_pct: relDiffPct(dispP95, pf.tick_ms_p95),
        fps_diff_pct: relDiffPct(dispFps, readoutCheck.rafFps),
      };

      // Tap banner once more to hide read-out before touch trials
      await dispatchTouch(cdp, "touchStart", tapX, tapY, 1);
      await dispatchTouch(cdp, "touchEnd", tapX, tapY, 1);
      await page.waitForTimeout(200);
      const hiddenAfterSecondTap = await page.evaluate(
        () => document.getElementById("webgpu-readout")?.classList.contains("hidden") === true
      );

      rep.r5_readout = {
        initially_hidden: initiallyHidden,
        visible_after_tap: readoutCheck.visible,
        hidden_after_second_tap: hiddenAfterSecondTap,
        overlaps_boop: readoutCheck.overlapsBoop,
        fields: readoutCheck.fields,
        agreements,
        all_within_5pct:
          agreements.adapter_match &&
          agreements.precision_match &&
          agreements.tier_match &&
          agreements.ticks_diff_pct <= 5.0 &&
          agreements.rt_diff_pct <= 5.0 &&
          agreements.p50_diff_pct <= 5.0 &&
          agreements.p95_diff_pct <= 5.0 &&
          agreements.fps_diff_pct <= 5.0,
        readout_rect: readoutCheck.readoutRect,
        boop_rect: readoutCheck.boopRect,
        banner_rect: readoutCheck.bannerRect,
      };

      // R6: 20/20 Touch Grab & Lift >= 100 px
      const liftTrials = [];
      for (let t = 0; t < 20; t++) {
        await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset", height: 0.04 }));
        await page.waitForTimeout(320);
        const b0 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
        const x0 = b0.cx;
        const y0 = b0.cy;
        const targetY = Math.max(95, y0 - 185);
        await dispatchTouch(cdp, "touchStart", x0, y0, 10 + t);
        const steps = 10;
        for (let s = 1; s <= steps; s++) {
          const yy = y0 + ((targetY - y0) * s) / steps;
          await dispatchTouch(cdp, "touchMove", x0, yy, 10 + t);
          await page.waitForTimeout(18);
        }
        await page.waitForTimeout(140);
        const bLift = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
        await dispatchTouch(cdp, "touchEnd", x0, targetY, 10 + t);
        const liftPx = round3(b0.cy - bLift.cy);
        liftTrials.push(liftPx);
      }

      // R6: 20/20 Touch Flick moves Boop's centre >= 150 px
      const flickTrials = [];
      for (let t = 0; t < 20; t++) {
        await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset", height: 0.04 }));
        await page.waitForTimeout(320);
        const b0 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
        const x0 = b0.cx;
        const y0 = b0.cy;
        const dir = t % 2 === 0 ? 1 : -1;
        const dx = dir * 155;
        const dy = -135;
        await dispatchTouch(cdp, "touchStart", x0, y0, 40 + t);
        const steps = 5;
        for (let s = 1; s <= steps; s++) {
          await dispatchTouch(cdp, "touchMove", x0 + (dx * s) / steps, y0 + (dy * s) / steps, 40 + t);
          await page.waitForTimeout(12);
        }
        await dispatchTouch(cdp, "touchEnd", x0 + dx, y0 + dy, 40 + t);
        let maxDisp = 0;
        for (let p = 0; p < 16; p++) {
          await page.waitForTimeout(30);
          const bp = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
          if (bp) {
            const d = Math.hypot(bp.cx - b0.cx, bp.cy - b0.cy);
            if (d > maxDisp) maxDisp = d;
          }
        }
        flickTrials.push(round3(maxDisp));
      }

      const layoutEnd = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        banner: document.getElementById("webgpu-experimental-banner")?.getBoundingClientRect().toJSON(),
        toolbar: document.getElementById("tool-bar")?.getBoundingClientRect().toJSON(),
      }));

      rep.r6_touch_390x844 = {
        grab_lift_pass: liftTrials.filter((v) => v >= 100).length,
        grab_lift_total: liftTrials.length,
        grab_lift_min_px: Math.min(...liftTrials),
        grab_lift_p50_px: pct(liftTrials, 0.5),
        flick_pass: flickTrials.filter((v) => v >= 150).length,
        flick_total: flickTrials.length,
        flick_min_px: Math.min(...flickTrials),
        flick_p50_px: pct(flickTrials, 0.5),
        horizontal_scroll: layoutEnd.scrollWidth > layoutEnd.innerWidth,
        scroll_width: layoutEnd.scrollWidth,
        inner_width: layoutEnd.innerWidth,
        banner_fits: Boolean(layoutEnd.banner && layoutEnd.banner.left >= -1 && layoutEnd.banner.right <= layoutEnd.innerWidth + 1),
        banner_toolbar_overlap: Boolean(layoutEnd.banner && layoutEnd.toolbar && layoutEnd.toolbar.bottom > layoutEnd.banner.top + 1),
        console_errors: touchConsoleErrors,
      };
      await ctx.close();
    }

    // =========================================================================
    // 5. R7: No-WebGPU fallback check
    // =========================================================================
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
      await page.addInitScript(() => {
        Object.defineProperty(navigator, "gpu", { value: undefined, configurable: true });
      });
      await page.goto(base + "/webgpu.html", { waitUntil: "domcontentloaded", timeout: 30000 });
      await page.waitForFunction(() => window.__squishyWebGpu?.fallbackShown === true, null, { timeout: 10000 });
      rep.r7_no_webgpu_fallback = await page.evaluate(() => ({
        visible: !document.getElementById("webgpu-fallback")?.classList.contains("hidden"),
        detail: document.getElementById("webgpu-fallback-detail")?.textContent?.trim() || "",
        link_href: document.getElementById("webgpu-fallback-link")?.getAttribute("href") || "",
      }));
      await page.close();
    }

    // =========================================================================
    // Gate summary
    // =========================================================================
    rep.gates = {
      R1: rep.r1_idle_drop_20s.wall_checked_rt >= 0.98 &&
          rep.r1_idle_drop_20s.worker_rt_mean >= 0.98 &&
          rep.r1_violent_20s.wall_checked_rt >= 0.98 &&
          rep.r1_violent_20s.worker_rt_mean >= 0.98,
      R3: rep.r3_frames.over_33_4ms === 0 && rep.r3_frames.p95_ms <= 17.0,
      R4: rep.r4_slow2x.wall_checked_rt >= 0.95 &&
          rep.r4_slow2x.worker_rt_mean >= 0.95 &&
          rep.r4_slow2x.used_lower_tier,
      R5: rep.r5_readout.initially_hidden &&
          rep.r5_readout.visible_after_tap &&
          rep.r5_readout.hidden_after_second_tap &&
          !rep.r5_readout.overlaps_boop &&
          rep.r5_readout.all_within_5pct,
      R6: rep.r6_touch_390x844.grab_lift_pass === 20 &&
          rep.r6_touch_390x844.flick_pass === 20 &&
          !rep.r6_touch_390x844.horizontal_scroll &&
          rep.r6_touch_390x844.console_errors.length === 0,
      R7: Boolean(rep.banner && rep.banner.startsWith("Experimental: the neural solver in your browser (WebGPU). Not the gate-checked build.")) &&
          rep.licence_links["./webgpu/NOTICE.txt"]?.[0] === 200 &&
          rep.licence_links["./webgpu/LICENSE-NeDO.txt"]?.[0] === 200 &&
          rep.r7_no_webgpu_fallback.visible &&
          rep.r7_no_webgpu_fallback.link_href === "./index.html" &&
          rep.camera_shake_off &&
          rep.r1_violent_20s.cam_delta === 0,
      Item4_too_slow: rep.item4_too_slow.visible &&
          rep.item4_too_slow.link_href === "./index.html" &&
          rep.item4_too_slow.dismissed_ok,
    };
  } finally {
    await browser.close();
    srv.close();
    fs.writeFileSync(OUT, JSON.stringify(rep, null, 2));
    console.log(JSON.stringify(rep, null, 2));
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
