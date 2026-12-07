"use strict";
/**
 * Real-GPU verification for Paper 17 (Phong Deformation 48,832-triangle fine skin)
 * and Paper 15 (AudioWorklet continuous contact & barycentric gains) on Metal Chromium.
 *
 * Runs against `python -m server --backend toy` on the Mac lab (M6) via scripts/mac_job.py:
 *   1. Measures 120-frame GPU frame times with Phong skin OFF (coarse 3,052 tris) vs ON (48,832 tris)
 *   2. Verifies the Settings panel switch `#set-sense-phong` toggles Phong skin live
 *   3. Captures a 5-panel close-up squash filmstrip (`out/filmstrip_phong_squash.png`),
 *      including an exact same-frame paused peak-squash A/B comparison (Phong 48k vs Coarse 3k)
 *   4. Verifies graceful fallback on multi-body (`second_body`) and recovery on `reset`
 *   5. Verifies AudioWorklet modal synth + continuous contact loads with zero console errors
 */

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const OUT_DIR = process.argv[2] || "out";
const PY = process.argv[3] || "python";

function pct(values, p) {
  if (!values.length) return 0;
  const s = values.slice().sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.max(0, Math.floor((s.length - 1) * p)))];
}

function mean(values) {
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : 0;
}

function httpGetJson(url) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: 1500 }, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => {
        if (res.statusCode !== 200) return reject(new Error(`HTTP ${res.statusCode}`));
        try {
          resolve(JSON.parse(body));
        } catch (e) {
          reject(e);
        }
      });
    });
    req.on("error", reject);
    req.on("timeout", () => {
      req.destroy();
      reject(new Error("timeout"));
    });
  });
}

async function startRealServer() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const pidPath = path.join(OUT_DIR, "phong_server.json");
  try {
    fs.unlinkSync(pidPath);
  } catch {
    // ignore
  }
  const proc = spawn(
    PY,
    [
      "-m",
      "server",
      "--backend",
      "toy",
      "--port",
      "0",
      "--test-commands",
      "--allow-no-origin",
      "--client-dir",
      "client",
      "--pid-file",
      pidPath,
      "--no-cmdlog",
      "--transport",
      "aiohttp",
    ],
    { stdio: ["ignore", "pipe", "pipe"] }
  );
  let logs = "";
  proc.stdout.on("data", (d) => {
    const s = d.toString();
    logs += s;
    process.stdout.write("[srv] " + s);
  });
  proc.stderr.on("data", (d) => {
    const s = d.toString();
    logs += s;
    process.stderr.write("[srv-err] " + s);
  });

  const deadline = Date.now() + 25000;
  let port = 0;
  while (Date.now() < deadline) {
    if (proc.exitCode !== null) {
      throw new Error(`Server exited early (${proc.exitCode}): ${logs}`);
    }
    if (fs.existsSync(pidPath)) {
      try {
        const info = JSON.parse(fs.readFileSync(pidPath, "utf8"));
        if (info && Number(info.port) > 0) port = Number(info.port);
      } catch {
        // ignore
      }
    }
    if (!port) {
      const m = logs.match(/127\.0\.0\.1:(\d+)/);
      if (m) port = Number(m[1]);
    }
    if (port > 0) {
      try {
        await httpGetJson(`http://127.0.0.1:${port}/healthz`);
        return { proc, port };
      } catch {
        // retry
      }
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  proc.kill("SIGTERM");
  throw new Error(`Server did not become healthy: ${logs}`);
}

async function launchBrowser() {
  const metal = [
    "--use-angle=metal",
    "--enable-gpu",
    "--ignore-gpu-blocklist",
    "--enable-gpu-rasterization",
    "--autoplay-policy=no-user-gesture-required",
  ];
  const sw = [
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
    "--autoplay-policy=no-user-gesture-required",
  ];
  const candidates =
    process.platform === "darwin"
      ? [
          { headless: true, args: metal },
          { headless: true, channel: "chromium", args: metal },
          { headless: true, args: sw },
        ]
      : [{ headless: true, args: sw }];
  let lastErr = null;
  for (const opts of candidates) {
    try {
      return await chromium.launch(opts);
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr;
}

async function measureFrames(page, count = 120) {
  return page.evaluate(
    (n) =>
      new Promise((resolve) => {
        const dts = [];
        const cpuMs = [];
        let last = 0;
        const step = (now) => {
          if (last > 0) {
            dts.push(now - last);
            const vs = window.__squishy.getSensesState().visual;
            cpuMs.push(vs.phongSkinCpuMs || 0);
          }
          last = now;
          if (dts.length >= n) {
            resolve({
              dts,
              cpuMs,
              visual: window.__squishy.getSensesState().visual,
              renderStats: window.__squishy.getRenderStats(),
            });
          } else {
            requestAnimationFrame(step);
          }
        };
        requestAnimationFrame(step);
      }),
    count
  );
}

async function stitchFilmstrip(page, tiles, outPath) {
  const dataUrl = await page.evaluate(async (items) => {
    const imgs = await Promise.all(
      items.map(
        (it) =>
          new Promise((resolve, reject) => {
            const img = new Image();
            img.onload = () => resolve({ img, label: it.label });
            img.onerror = reject;
            img.src = "data:image/png;base64," + it.b64;
          })
      )
    );
    const tileW = 420;
    const tileH = 315;
    const pad = 10;
    const bannerH = 34;
    const canvas = document.createElement("canvas");
    canvas.width = imgs.length * tileW + (imgs.length + 1) * pad;
    canvas.height = tileH + bannerH + pad * 2;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    imgs.forEach(({ img, label }, idx) => {
      const x = pad + idx * (tileW + pad);
      const y = pad;
      ctx.drawImage(img, x, y, tileW, tileH);
      ctx.strokeStyle = "#334155";
      ctx.lineWidth = 2;
      ctx.strokeRect(x, y, tileW, tileH);

      ctx.fillStyle = "#1e293b";
      ctx.fillRect(x, y + tileH, tileW, bannerH);
      ctx.fillStyle = "#f8fafc";
      ctx.font = "bold 15px -apple-system, BlinkMacSystemFont, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(label, x + tileW / 2, y + tileH + bannerH / 2);
    });
    return canvas.toDataURL("image/png");
  }, tiles);
  const base64 = dataUrl.replace(/^data:image\/png;base64,/, "");
  fs.writeFileSync(outPath, Buffer.from(base64, "base64"));
}

async function main() {
  const { proc, port } = await startRealServer();
  const browser = await launchBrowser();
  const pageErrors = [];
  const consoleErrors = [];

  try {
    const context = await browser.newContext({ viewport: { width: 960, height: 720 } });
    const page = await context.newPage();
    page.on("pageerror", (e) => {
      pageErrors.push(String(e));
      console.error("[pageerror]", e);
    });
    page.on("console", (msg) => {
      if (msg.type() === "error" || msg.type() === "warning") {
        console.error(`[console.${msg.type()}]`, msg.text());
      }
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("requestfailed", (req) => {
      console.error("[requestfailed]", req.url(), req.failure()?.errorText);
    });

    await page.goto(`http://127.0.0.1:${port}/?ui=1`, { waitUntil: "domcontentloaded", timeout: 25000 });
    await page.waitForFunction(
      () =>
        window.__squishy &&
        window.__squishy.connectionState === "ready" &&
        window.__squishy.getMetrics().snapshotsReceived >= 6,
      null,
      { timeout: 25000 }
    );

    console.log("STEP 1: connected & ready");
    // Wait for Phong asset to finish loading
    await page.waitForFunction(
      () => window.__squishy.getSensesState().visual.phongSkinReady === true,
      null,
      { timeout: 15000 }
    );
    console.log("STEP 2: phongSkinReady=true");

    // Unlock audio via user gesture & verify Paper 15 AudioWorklet loads cleanly
    await page.mouse.click(480, 360);
    await page.waitForTimeout(350);

    const renderer = await page.evaluate(() => window.__squishy.renderer);
    const audioStatus = await page.evaluate(() => window.__squishy.getAudioStatus());

    // 1. Measure baseline (Phong OFF, coarse 3,052 tris) over 120 frames
    await page.evaluate(() => window.__squishy.setSensesSettings({ phongSkin: false }));
    await page.waitForTimeout(250);
    const offMeas = await measureFrames(page, 120);
    console.log("STEP 3: offMeas done, meanMs=" + mean(offMeas.dts).toFixed(2));

    // 2. Toggle Phong skin ON via actual Settings panel checkbox `#set-sense-phong`
    await page.evaluate(() => window.__squishy.setSettingsVisible(true));
    await page.waitForSelector("#set-sense-phong", { state: "visible", timeout: 5000 });
    await page.evaluate(() => {
      const el = document.getElementById("set-sense-phong");
      if (el) el.scrollIntoView({ block: "center" });
    });
    await page.click("#set-sense-phong");
    await page.evaluate(() => window.__squishy.setSettingsVisible(false));
    await page.waitForFunction(
      () => window.__squishy.getSensesState().visual.phongSkinActive === true,
      null,
      { timeout: 5000 }
    );
    await page.waitForTimeout(250);
    const onMeas = await measureFrames(page, 120);
    console.log("STEP 4: onMeas done, meanMs=" + mean(onMeas.dts).toFixed(2));

    // 3. Close-up squash filmstrip (5 panels, including exact same-frame peak-squash Phong vs Coarse!)
    await page.evaluate(async () => {
      window.__squishy.setUiVisible(false);
      await window.__squishy.sendCommand({ cmd: "test_seed", seed: 2026 });
      await window.__squishy.sendCommand({ cmd: "set_preset", preset: 1 }); // Gummy: crisp, juicy volume-honest squash
      window.__squishy.setCamera([0.24, 0.29, 0.68], [0.0, 0.21, 0.0]);
    });
    await page.waitForTimeout(300);

    const tiles = [];
    const snapTile = async (label) => {
      await page.evaluate(() => window.__squishy.render());
      const buf = await page.screenshot({ type: "png" });
      tiles.push({ label, b64: buf.toString("base64") });
    };

    // Panel 1: Rest Phong 48k
    await snapTile("1. Rest (Phong 48.8k tris)");

    // Drop Boop cleanly from y = 0.26 m at -2.6 m/s for a juicy ~35% floor squash
    await page.evaluate(async () => {
      await window.__squishy.sendCommand({ cmd: "test_pause", on: true });
      const pPlace = window.__squishy.sendCommand({
        cmd: "test_place",
        body: 0,
        pos: [0.0, 0.26, 0.0],
        vel: [0.0, -2.6, 0.0],
        rest: true,
      });
      const pStep = window.__squishy.sendCommand({ cmd: "test_step", frames: 4 });
      await Promise.all([pPlace, pStep]);
    });
    await page.waitForTimeout(120);
    await snapTile("2. Pre-Impact Drop (Phong 48.8k)");

    // Step to peak squash on floor (scan frames 1..14 for minimum body height)
    const peakInfo = await page.evaluate(async () => {
      let minH = Infinity;
      let bestStep = 1;
      for (let s = 1; s <= 14; s++) {
        await window.__squishy.sendCommand({ cmd: "test_step", frames: 1 });
        await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
        const align = window.__squishy.getFaceHeadAlignment(0);
        const h = align ? align.drawnBodyHeight : 1.0;
        if (h < minH) {
          minH = h;
          bestStep = s;
        } else if (s >= bestStep + 2 && minH < 0.35) {
          break;
        }
      }
      return { minH, bestStep };
    });
    console.log("STEP 5: peakInfo=" + JSON.stringify(peakInfo));

    // Re-run cleanly to exact peak squash frame so Panel 3 (Phong) & Panel 4 (Coarse) freeze peak squash
    await page.evaluate(async (targetFrames) => {
      const pPlace = window.__squishy.sendCommand({
        cmd: "test_place",
        body: 0,
        pos: [0.0, 0.26, 0.0],
        vel: [0.0, -2.6, 0.0],
        rest: true,
      });
      const pStep = window.__squishy.sendCommand({ cmd: "test_step", frames: 4 + targetFrames });
      await Promise.all([pPlace, pStep]);
    }, peakInfo.bestStep);
    await page.waitForTimeout(150);

    // Panel 3: Peak Floor Squash — Phong 48.8k tris
    await page.evaluate(() => window.__squishy.setSensesSettings({ phongSkin: true }));
    await page.waitForTimeout(100);
    await snapTile("3. Peak Squash (Phong 48.8k)");

    // Panel 4: Exact Same Peak Squash Frame — Coarse 3.0k tris
    await page.evaluate(() => window.__squishy.setSensesSettings({ phongSkin: false }));
    await page.waitForTimeout(100);
    await snapTile("4. Peak Squash (Coarse 3.0k)");

    // Panel 5: Elastic Rebound + Skin Waves (Phong 48.8k)
    await page.evaluate(async () => {
      window.__squishy.setSensesSettings({ phongSkin: true });
      await window.__squishy.sendCommand({ cmd: "test_step", frames: 8 });
    });
    await page.waitForTimeout(150);
    await snapTile("5. Rebound + Waves (Phong 48.8k)");

    await stitchFilmstrip(page, tiles, path.join(OUT_DIR, "filmstrip_phong_squash.png"));
    console.log("STEP 6: filmstrip stitched");

    // Unpause and test multi-body fallback + recovery on reset
    await page.evaluate(async () => {
      await window.__squishy.sendCommand({ cmd: "test_pause", on: false });
      await window.__squishy.sendCommand({ cmd: "set_sandbox", on: true });
      await window.__squishy.sendCommand({ cmd: "second_body", on: true });
    });
    await page.waitForTimeout(300);
    const multiVisual = await page.evaluate(() => window.__squishy.getSensesState().visual);

    await page.evaluate(async () => {
      await window.__squishy.sendCommand({ cmd: "second_body", on: false });
      await window.__squishy.sendCommand({ cmd: "reset" });
    });
    await page.waitForTimeout(300);
    const recoveredVisual = await page.evaluate(() => window.__squishy.getSensesState().visual);

    const clientConsoleErrors = await page.evaluate(() => window.__squishy.consoleErrors);

    const summarize = (m) => ({
      frames: m.dts.length,
      dtMeanMs: Number(mean(m.dts).toFixed(3)),
      dtP50Ms: Number(pct(m.dts, 0.5).toFixed(3)),
      dtP95Ms: Number(pct(m.dts, 0.95).toFixed(3)),
      fpsMean: Number((1000 / Math.max(1e-3, mean(m.dts))).toFixed(2)),
      fpsP50: Number((1000 / Math.max(1e-3, pct(m.dts, 0.5))).toFixed(2)),
      phongCpuMeanMs: Number(mean(m.cpuMs).toFixed(4)),
      phongCpuP95Ms: Number(pct(m.cpuMs, 0.95).toFixed(4)),
      triangles: m.renderStats.triangles,
      drawCalls: m.renderStats.drawCalls,
      phongSkinActive: m.visual.phongSkinActive,
      phongSkinFineTris: m.visual.phongSkinFineTris,
    });

    const report = {
      renderer,
      audioStatus,
      coarseOff: summarize(offMeas),
      phongOn: summarize(onMeas),
      squashPeak: peakInfo,
      fallbackCheck: {
        multiBodyActive: multiVisual.phongSkinActive,
        multiBodyReason: multiVisual.phongSkinFallbackReason,
        recoveredActive: recoveredVisual.phongSkinActive,
        recoveredReason: recoveredVisual.phongSkinFallbackReason,
      },
      consoleErrors,
      pageErrors,
      clientConsoleErrors,
      holds60Fps:
        pct(onMeas.dts, 0.5) <= 17.5 &&
        pct(onMeas.dts, 0.95) <= 20.0 &&
        mean(onMeas.dts) <= 17.5 &&
        onMeas.visual.phongSkinActive === true &&
        audioStatus.modalWorkletLoaded === true &&
        audioStatus.modalReady === true &&
        consoleErrors.length === 0 &&
        pageErrors.length === 0 &&
        clientConsoleErrors.length === 0,
    };

    fs.writeFileSync(path.join(OUT_DIR, "phong_gpu_report.json"), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));

    if (!report.holds60Fps) {
      process.exitCode = 1;
    }
  } finally {
    await browser.close();
    try {
      proc.kill("SIGTERM");
    } catch {
      // ignore
    }
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
