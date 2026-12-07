"use strict";
/**
 * Full browser E2E verification for Boop Senses (C1, C4, C6, C10, C13 + Paper 01 skin waves),
 * HUD switches, pointer-to-grab latency, frame-time before/after comparison, and the
 * Mind-at-Work filmstrip (pet -> slap -> sulk -> forgive).
 *
 * Runs against BOTH:
 *   1. tests/e2e/mock_server.py
 *   2. Real server with stand-in backend (SQUISHY_SERVER_CMD or `python -m server --backend toy ...`)
 *
 * Designed to run on the Mac lab (Metal GPU) via scripts/mac_job.py.
 */

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const http = require("http");

const OUT_DIR = process.argv[2] || path.join("out");
const PY = process.argv[3] || "python";

function pct(values, p) {
  if (!values.length) return 0;
  const s = values.slice().sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.max(0, Math.floor((s.length - 1) * p)))];
}

function mean(values) {
  if (!values.length) return 0;
  return values.reduce((a, b) => a + b, 0) / values.length;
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

function startMockServer() {
  return new Promise((resolve, reject) => {
    const p = spawn(
      PY,
      ["tests/e2e/mock_server.py", "--port", "0", "--test-commands", "--loading-ms", "180", "--no-pid-file"],
      { stdio: ["ignore", "pipe", "pipe"] }
    );
    let buf = "";
    const timer = setTimeout(() => reject(new Error("mock_server timeout: " + buf)), 20000);
    p.stdout.on("data", (d) => {
      buf += d.toString();
      const m = buf.match(/MOCK_SERVER_READY http:\/\/127\.0\.0\.1:(\d+)\//);
      if (m) {
        clearTimeout(timer);
        resolve({ proc: p, port: Number(m[1]) });
      }
    });
    p.stderr.on("data", (d) => (buf += d.toString()));
    p.on("exit", (c) => reject(new Error("mock_server exited " + c + ": " + buf)));
  });
}

async function startRealServer() {
  const pidPath = path.join(OUT_DIR, "real_server.json");
  try {
    fs.unlinkSync(pidPath);
  } catch {
    // ignore
  }
  const envCmd = (process.env.SQUISHY_SERVER_CMD || "").trim();
  let proc;
  let logs = "";
  if (envCmd) {
    proc = spawn(envCmd, { shell: true, stdio: ["ignore", "pipe", "pipe"] });
  } else {
    proc = spawn(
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
  }
  proc.stdout.on("data", (d) => (logs += d.toString()));
  proc.stderr.on("data", (d) => (logs += d.toString()));

  const deadline = Date.now() + 25000;
  let port = 0;
  while (Date.now() < deadline) {
    if (proc.exitCode !== null) {
      throw new Error(`Real server exited early (${proc.exitCode}): ${logs}`);
    }
    for (const cand of [pidPath, path.join("runs", "server.json")]) {
      if (fs.existsSync(cand)) {
        try {
          const info = JSON.parse(fs.readFileSync(cand, "utf8"));
          if (info && Number(info.port) > 0) {
            port = Number(info.port);
            break;
          }
        } catch {
          // ignore
        }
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
  throw new Error(`Real server did not become healthy (port=${port}): ${logs}`);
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

async function measureFrameWindow(page, nFrames = 90) {
  return page.evaluate(
    (count) =>
      new Promise((resolve) => {
        const dts = [];
        let last = 0;
        const step = (now) => {
          if (last > 0) dts.push(now - last);
          last = now;
          if (dts.length >= count) {
            resolve({
              dts,
              senses: window.__squishy.getSensesState(),
              renderStats: window.__squishy.getRenderStats(),
            });
          } else {
            requestAnimationFrame(step);
          }
        };
        requestAnimationFrame(step);
      }),
    nFrames
  );
}

async function runGrabLatencyProbes(page, nProbes = 5) {
  await page.evaluate(() => {
    window.__squishy.selectTool(0);
    window.__squishy.setUiVisible(false);
  });
  let minGainSeen = 1.0;
  for (let i = 0; i < nProbes; i++) {
    const b = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    if (!b) break;
    const sx = Math.round(b.cx);
    const sy = Math.round(b.cy);
    await page.mouse.move(sx, sy);
    await page.waitForTimeout(30);
    await page.mouse.down({ button: "left" });
    for (let step = 1; step <= 6; step++) {
      await page.mouse.move(sx + step * 24, sy - step * 8);
      await page.waitForTimeout(18);
      const g = await page.evaluate(() => window.__squishy.getSensesState().pseudoHaptics.gain);
      if (g < minGainSeen) minGainSeen = g;
    }
    await page.mouse.up({ button: "left" });
    await page.waitForTimeout(140);
  }
  const stats = await page.evaluate(() => window.__squishy.getGrabLatencyStats());
  return { ...stats, minGainSeen: Number(minGainSeen.toFixed(4)) };
}

async function captureMindFilmstrip(page) {
  await page.evaluate(() => {
    window.__squishy.setUiVisible(false);
    window.__squishy.setDebugVisible(false);
    window.__squishy.setSensesSettings({ master: true, mind: true });
    window.__squishy.setCamera([0.0, 0.34, 0.44], [0.0, 0.31, 0.02]);
    window.__squishy.resetMind();
  });
  await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset" }));
  await page.waitForTimeout(250);

  const result = await page.evaluate(async () => {
    const waitRaf = (n = 2) =>
      new Promise((resolve) => {
        let k = 0;
        const f = () => (++k >= n ? resolve() : requestAnimationFrame(f));
        requestAnimationFrame(f);
      });
    const glCanvas = document.querySelector("canvas");
    const stages = [];

    const snap = async (title) => {
      await waitRaf(4);
      window.__squishy.render();
      const c = document.createElement("canvas");
      c.width = glCanvas.width;
      c.height = glCanvas.height;
      c.getContext("2d").drawImage(glCanvas, 0, 0);
      const ms = window.__squishy.getMindState();
      const fs = window.__squishy.getFaceState(0);
      stages.push({
        title,
        regime: ms.regime,
        trust: ms.trust,
        valence: ms.valence,
        gazeL: fs ? fs.gazeL : [0, 0],
        happyArc: fs ? Number(fs.params.happyArc.toFixed(2)) : 0,
        squintX: fs ? Number(fs.params.squintX.toFixed(2)) : 0,
        mouthCurve: fs ? Number(fs.params.mouthCurve.toFixed(2)) : 0,
        canvas: c,
      });
    };

    // Pause physics gently so Boop stays right in the face close-up frame
    await window.__squishy.sendCommand({ cmd: "test_pause", on: true });
    await window.__squishy.sendCommand({ cmd: "test_step", frames: 2 });
    await waitRaf(3);

    // 1. Baseline Idle (BODY_FLAG.POSE_ACTIVE = 8)
    window.__squishy.resetMind();
    window.__squishy.stepMindDirect({
      dt: 1 / 60,
      body: { state: 0, flags: 8, tear_progress: 0, core_speed: 0 },
      headPos: [0, 0.33, 0],
    });
    await snap("1. Baseline (Idle)");

    // 2. Gentle Pet -> Affectionate
    for (let i = 0; i < 240; i++) {
      window.__squishy.stepMindDirect({
        dt: 1 / 60,
        body: { state: 0, flags: 8, tear_progress: 0, core_speed: 0.05 },
        headPos: [0, 0.33, 0],
        cursorWorldPos: [0, 0.36, 0.08],
        gentlePet: true,
        petIntensity: 1.0,
      });
    }
    await snap("2. Pet -> Affectionate");

    // 3. Harsh Slaps -> Flinch
    for (let hit = 0; hit < 4; hit++) {
      window.__squishy.stepMindDirect({
        dt: 1 / 60,
        body: { state: 3, flags: 8, tear_progress: 0, core_speed: 2.5 },
        headPos: [0, 0.33, 0],
        activeTool: 6, // BAT
        cursorActing: true,
        events: [{ type: 1, body: 0, a: 0x30000000, b: 0x20000001, magnitude: 4.5, param: 5.8 }],
      });
    }
    await snap("3. Slap -> Flinch");

    // 4. Post-slap Sulk (averted gaze, furrowed brow, deep frown)
    for (let i = 0; i < 200; i++) {
      window.__squishy.stepMindDirect({
        dt: 1 / 60,
        body: { state: 0, flags: 8, tear_progress: 0, core_speed: 0 },
        headPos: [0, 0.33, 0],
        activeTool: 0, // GRAB
      });
    }
    await snap("4. Sulk (Averted Gaze)");

    // 5. Heal + gentle reassurance -> Forgiving
    window.__squishy.stepMindDirect({
      dt: 1 / 60,
      body: { state: 10, flags: 8, tear_progress: 0, core_speed: 0 },
      headPos: [0, 0.33, 0],
      activeTool: 17,
      events: [{ type: 5, body: 0, a: 0, b: 0, magnitude: 0, param: 0 }],
    });
    for (let i = 0; i < 100; i++) {
      const mOut = window.__squishy.stepMindDirect({
        dt: 1 / 60,
        body: { state: 0, flags: 8, tear_progress: 0, core_speed: 0.05 },
        headPos: [0, 0.33, 0],
        cursorWorldPos: [0, 0.36, 0.08],
        gentlePet: true,
        petIntensity: 1.0,
      });
      if (mOut.regime === "forgiving") break;
    }
    await snap("5. Heal -> Forgive");

    // World-reset memory check: blade tear -> cmd:reset -> blade still feared!
    window.__squishy.stepMindDirect({
      dt: 1 / 60,
      body: { state: 3, flags: 8, tear_progress: 1.0, core_speed: 1.0 },
      headPos: [0, 0.33, 0],
      activeTool: 15, // BLADE
      cursorActing: true,
      events: [{ type: 2, body: 0, a: 1, b: 0x30000001, magnitude: 0.008, param: 1.0 }],
    });
    await window.__squishy.sendCommand({ cmd: "reset" });
    await waitRaf(2);
    const afterResetBlade = window.__squishy.stepMindDirect({
      dt: 1 / 60,
      body: { state: 0, flags: 8, tear_progress: 0, core_speed: 0 },
      headPos: [0, 0.33, 0],
      activeTool: 15, // BLADE
      cursorWorldPos: [0.22, 0.35, 0.25],
    });
    const resetMemCheck = {
      bladeThreatAfterReset: window.__squishy.getMindState().toolThreats["15"] || 0,
      regimeWithBladeAfterReset: afterResetBlade.regime,
    };

    // Unpause
    await window.__squishy.sendCommand({ cmd: "test_pause", on: false });

    // Compose a crisp 5-panel horizontal filmstrip contact sheet
    const tileW = 420;
    const tileH = 320;
    const pad = 12;
    const headerH = 44;
    const sheet = document.createElement("canvas");
    sheet.width = stages.length * (tileW + pad) + pad;
    sheet.height = tileH + headerH + pad * 2;
    const ctx = sheet.getContext("2d");
    ctx.fillStyle = "#161d2b";
    ctx.fillRect(0, 0, sheet.width, sheet.height);

    const individual = [];
    for (let i = 0; i < stages.length; i++) {
      const st = stages[i];
      const x = pad + i * (tileW + pad);
      const y = pad;
      ctx.fillStyle = "#232e44";
      ctx.fillRect(x, y, tileW, headerH);
      ctx.fillStyle = "#f1f5f9";
      ctx.font = "bold 14px system-ui, -apple-system, sans-serif";
      ctx.fillText(st.title, x + 10, y + 19);
      ctx.fillStyle = "#94a3b8";
      ctx.font = "12px monospace";
      ctx.fillText(
        `regime=${st.regime}  T=${st.trust.toFixed(2)}  V=${st.valence.toFixed(2)}`,
        x + 10,
        y + 36
      );
      // Center-crop square-ish region around Boop's face from 1280x720
      const srcH = st.canvas.height;
      const srcW = Math.round(srcH * (tileW / tileH));
      const sx = Math.round((st.canvas.width - srcW) * 0.5);
      ctx.drawImage(st.canvas, sx, 0, srcW, srcH, x, y + headerH, tileW, tileH);
      individual.push({
        title: st.title,
        regime: st.regime,
        trust: st.trust,
        valence: st.valence,
        gazeL: st.gazeL,
        happyArc: st.happyArc,
        squintX: st.squintX,
        mouthCurve: st.mouthCurve,
        pngDataUrl: st.canvas.toDataURL("image/png"),
      });
    }

    return {
      sheetDataUrl: sheet.toDataURL("image/png"),
      stages: individual,
      resetMemCheck,
    };
  });

  const sheetB64 = result.sheetDataUrl.replace(/^data:image\/png;base64,/, "");
  fs.writeFileSync(path.join(OUT_DIR, "filmstrip_mind_story.png"), Buffer.from(sheetB64, "base64"));

  const metaStages = [];
  for (let i = 0; i < result.stages.length; i++) {
    const s = result.stages[i];
    const fname = `mind_stage_${i + 1}_${s.regime}.png`;
    fs.writeFileSync(
      path.join(OUT_DIR, fname),
      Buffer.from(s.pngDataUrl.replace(/^data:image\/png;base64,/, ""), "base64")
    );
    metaStages.push({
      file: fname,
      title: s.title,
      regime: s.regime,
      trust: s.trust,
      valence: s.valence,
      gazeL: s.gazeL,
      happyArc: s.happyArc,
      squintX: s.squintX,
      mouthCurve: s.mouthCurve,
    });
  }
  return { stages: metaStages, resetMemCheck: result.resetMemCheck };
}

async function verifyServerRun(browser, name, url, doFilmstrip) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 } });
  const page = await context.newPage();
  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 25000 });
  await page.waitForFunction(
    () =>
      window.__squishy &&
      window.__squishy.connectionState === "ready" &&
      window.__squishy.getMetrics().snapshotsReceived >= 6,
    null,
    { timeout: 25000 }
  );
  await page.waitForTimeout(250);

  const renderer = await page.evaluate(() => window.__squishy.renderer);

  // 1. Check HUD switches & master toggle
  const hudCheck = await page.evaluate(() => {
    window.__squishy.setSettingsVisible(true);
    const master = document.getElementById("set-senses-master");
    const ids = [
      "set-sense-haptics",
      "set-sense-modal",
      "set-sense-vocal",
      "set-sense-mind",
      "set-sense-wrinkles",
      "set-sense-waves",
    ];
    const shake = document.getElementById("set-camera-shake");
    const allPresent = Boolean(master && shake && ids.every((id) => document.getElementById(id)));
    const allDefaultOn = Boolean(master?.checked && ids.every((id) => document.getElementById(id)?.checked));
    // Toggle master OFF via UI event
    master.click();
    const offState = window.__squishy.getSensesState().effective;
    const allOffWhenMasterOff = Object.values(offState).every((v) => v === false);
    // Toggle back ON
    master.click();
    const onState = window.__squishy.getSensesState().effective;
    const allOnAgain = Object.values(onState).every((v) => v === true);
    window.__squishy.setSettingsVisible(false);
    return { allPresent, allDefaultOn, allOffWhenMasterOff, allOnAgain };
  });

  // 2. User gesture unlocks Web Audio & loads BOTH AudioWorklets cleanly
  await page.mouse.click(640, 360);
  await page.waitForTimeout(550);
  if (doFilmstrip) {
    // Trigger an impact moment so modal strike + skin wave also execute on mock server
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "test_feel_reel", moment: "wall_hit" }));
    await page.waitForTimeout(380);
  }
  const audioStatus = await page.evaluate(() => window.__squishy.getAudioStatus());

  // 3. Frame-time BEFORE (Senses OFF) vs AFTER (Senses ON)
  await page.evaluate(() => {
    window.__squishy.setUiVisible(false);
    window.__squishy.setSensesSettings({ master: false });
  });
  await page.waitForTimeout(150);
  const beforeWin = await measureFrameWindow(page, 90);

  await page.evaluate(() => {
    window.__squishy.setSensesSettings({ master: true });
  });
  await page.waitForTimeout(150);
  const afterWin = await measureFrameWindow(page, 90);

  // 4. Pointer-to-grab latency probes
  const grabLatency = await runGrabLatencyProbes(page, 5);

  // 5. Optional Mind filmstrip (on mock server with deterministic pause/step)
  let mindFilmstrip = null;
  if (doFilmstrip) {
    mindFilmstrip = await captureMindFilmstrip(page);
  }

  const hookErrors = await page.evaluate(() => window.__squishy.consoleErrors || []);
  const allErrors = [...consoleErrors, ...pageErrors, ...hookErrors.map((e) => e.message)];

  await context.close();

  return {
    server: name,
    renderer,
    consoleErrorCount: allErrors.length,
    consoleErrors: allErrors,
    hudCheck,
    audioStatus,
    frameTimesBeforeOff: {
      p50Ms: Number(pct(beforeWin.dts, 0.5).toFixed(2)),
      p95Ms: Number(pct(beforeWin.dts, 0.95).toFixed(2)),
      meanMs: Number(mean(beforeWin.dts).toFixed(2)),
    },
    frameTimesAfterOn: {
      p50Ms: Number(pct(afterWin.dts, 0.5).toFixed(2)),
      p95Ms: Number(pct(afterWin.dts, 0.95).toFixed(2)),
      meanMs: Number(mean(afterWin.dts).toFixed(2)),
      wrinkleLastMs: afterWin.senses.visual.wrinkleLastMs,
      skinWaveLastMs: afterWin.senses.visual.skinWaveLastMs,
      skinWaveMode: afterWin.senses.visual.skinWaveMode,
      drawCalls: afterWin.renderStats.drawCalls,
    },
    grabLatency,
    mindFilmstrip,
  };
}

(async () => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const browser = await launchBrowser();
  const report = { mock: null, realServer: null };

  try {
    // Run 1: Mock Server
    const mock = await startMockServer();
    try {
      report.mock = await verifyServerRun(browser, "mock_server", `http://127.0.0.1:${mock.port}/`, true);
    } finally {
      mock.proc.kill("SIGTERM");
    }

    // Run 2: Real Server with ToyBackend (stand-in backend)
    const real = await startRealServer();
    try {
      report.realServer = await verifyServerRun(
        browser,
        "real_server_toy",
        `http://127.0.0.1:${real.port}/`,
        false
      );
    } finally {
      real.proc.kill("SIGTERM");
    }
  } finally {
    await browser.close();
  }

  fs.writeFileSync(path.join(OUT_DIR, "senses_e2e_report.json"), JSON.stringify(report, null, 2) + "\n");
  console.log("SENSES_E2E_REPORT", JSON.stringify(report));

  // Hard assertions so exit code reflects pass/fail cleanly
  const fail = (msg) => {
    console.error("FAIL:", msg);
    process.exit(1);
  };
  for (const [k, r] of Object.entries(report)) {
    if (!r) fail(`missing report for ${k}`);
    if (r.consoleErrorCount !== 0) fail(`${k} had ${r.consoleErrorCount} console errors: ${JSON.stringify(r.consoleErrors)}`);
    if (!r.hudCheck.allPresent || !r.hudCheck.allDefaultOn || !r.hudCheck.allOffWhenMasterOff || !r.hudCheck.allOnAgain) {
      fail(`${k} HUD check failed: ${JSON.stringify(r.hudCheck)}`);
    }
    if (!r.audioStatus.unlocked || !r.audioStatus.modalReady || !r.audioStatus.modalWorkletLoaded || !r.audioStatus.vocalWorkletLoaded) {
      fail(`${k} AudioWorklets failed to load: ${JSON.stringify(r.audioStatus)}`);
    }
  }
  const mf = report.mock.mindFilmstrip;
  if (!mf || mf.stages.length !== 5) fail("mind filmstrip missing stages");
  if (mf.stages[1].regime !== "affectionate") fail(`stage 2 expected affectionate, got ${mf.stages[1].regime}`);
  if (mf.stages[2].regime !== "flinch") fail(`stage 3 expected flinch, got ${mf.stages[2].regime}`);
  if (mf.stages[3].regime !== "sulk") fail(`stage 4 expected sulk, got ${mf.stages[3].regime}`);
  if (mf.stages[4].regime !== "forgiving") fail(`stage 5 expected forgiving, got ${mf.stages[4].regime}`);
  if (!(mf.resetMemCheck.bladeThreatAfterReset > 0.5 && mf.resetMemCheck.regimeWithBladeAfterReset === "cower")) {
    fail(`world reset memory check failed: ${JSON.stringify(mf.resetMemCheck)}`);
  }
  console.log("ALL_SENSES_E2E_CHECKS_PASSED");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
