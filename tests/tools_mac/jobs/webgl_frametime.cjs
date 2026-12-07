// Client frame time on a real GPU of a Mac (Metal through ANGLE): a test job for the Mac lab (scripts/mac_job.py).
//
// It starts the project's mock server (tests/e2e/mock_server.py, loopback only), opens the client in Playwright's
// Chromium, reads WEBGL_debug_renderer_info, and stops when the renderer is software (SwiftShader) or not the GPU.
// Then it records the requestAnimationFrame intervals for --seconds of the default scene and of the feel reel
// (test_feel_reel, started again each 3.4 s so it plays for the whole window), and writes p50, p95 and p99.
// This is NOT a gate of the build (the gate is on the NVIDIA card): it is an early reading on a real GPU.
//
//   node webgl_frametime.cjs --seconds 30 --out out/webgl.json
//
// Two pacings: "paced" (Chromium's own 60 Hz begin-frame clock: does a frame fit in 16.7 ms?) and "unpaced"
// (--disable-frame-rate-limit --disable-gpu-vsync: the interval is the frame cost).
"use strict";

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const SECONDS = Number(arg("--seconds", "30"));
const OUT = arg("--out", "out/webgl.json");
const PY = arg("--python", "python");
const W = Number(arg("--width", "1280"));
const H = Number(arg("--height", "720"));

function startMock() {
  return new Promise((resolve, reject) => {
    const p = spawn(PY, ["tests/e2e/mock_server.py", "--port", "0", "--test-commands", "--loading-ms", "250",
      "--no-pid-file"], { stdio: ["ignore", "pipe", "pipe"] });
    let buf = "";
    const timer = setTimeout(() => reject(new Error("mock server: no MOCK_SERVER_READY in 20 s: " + buf)), 20000);
    p.stdout.on("data", (d) => {
      buf += d.toString();
      const m = buf.match(/MOCK_SERVER_READY http:\/\/127\.0\.0\.1:(\d+)\//);
      if (m) { clearTimeout(timer); resolve({ proc: p, port: Number(m[1]) }); }
    });
    p.stderr.on("data", (d) => { buf += d.toString(); });
    p.on("exit", (c) => reject(new Error("mock server ended early, code " + c + ": " + buf)));
  });
}

function stats(xs) {
  const s = [...xs].sort((a, b) => a - b);
  const q = (p) => s.length ? s[Math.min(s.length - 1, Math.floor(p * (s.length - 1) + 0.5))] : null;
  const mean = s.reduce((a, b) => a + b, 0) / (s.length || 1);
  const r = (v) => (v == null ? null : Math.round(v * 100) / 100);
  return { n: s.length, p50: r(q(0.5)), p95: r(q(0.95)), p99: r(q(0.99)), max: r(s[s.length - 1]), mean: r(mean),
    over_16_7ms: s.filter((v) => v > 16.7).length, over_33ms: s.filter((v) => v > 33.4).length };
}

async function measure(page, seconds, reel) {
  // rAF intervals in the page; the feel reel is started again each 3.4 s from Node.
  await page.evaluate(() => {
    window.__ft = []; window.__ftOn = true; let last = performance.now();
    const loop = (t) => { if (!window.__ftOn) return; window.__ft.push(t - last); last = t; requestAnimationFrame(loop); };
    requestAnimationFrame((t) => { last = t; requestAnimationFrame(loop); });
  });
  const end = Date.now() + seconds * 1000;
  let restarts = 0;
  while (Date.now() < end) {
    if (reel) {
      await page.evaluate(() => window.__squishy.sendCommand({ cmd: "test_feel_reel", action: "start" }));
      restarts++;
    }
    await page.waitForTimeout(Math.min(3400, Math.max(0, end - Date.now())));
  }
  const ft = await page.evaluate(() => { window.__ftOn = false; return window.__ft.slice(1); });
  if (reel) await page.evaluate(() => window.__squishy.sendCommand({ cmd: "test_feel_reel", action: "stop" }));
  const m = await page.evaluate(() => {
    const x = window.__squishy.getMetrics();
    return { clientFrameMsP50: x.frameMsP50, clientFrameMsP95: x.frameMsP95, fps: x.fps, nTris: x.nTris,
      snapshotsReceived: x.snapshotsReceived, consoleErrorCount: x.consoleErrorCount,
      render: window.__squishy.getRenderStats ? window.__squishy.getRenderStats() : null };
  });
  return { raf_ms: stats(ft), client: m, reel_restarts: restarts };
}

async function tryLaunch(opts) {
  const browser = await chromium.launch(opts);
  const ctx = await browser.newContext({ viewport: { width: W, height: H } });
  const page = await ctx.newPage();
  const gl = await page.evaluate(() => {
    const c = document.createElement("canvas");
    const g = c.getContext("webgl2") || c.getContext("webgl");
    if (!g) return { webgl: false };
    const e = g.getExtension("WEBGL_debug_renderer_info");
    return { webgl: true, vendor: e ? g.getParameter(e.UNMASKED_VENDOR_WEBGL) : g.getParameter(g.VENDOR),
      renderer: e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : g.getParameter(g.RENDERER) };
  });
  return { browser, page, gl };
}

const isRealGpu = (gl) => gl.webgl && /apple/i.test(gl.renderer || "") && !/swiftshader|software|llvmpipe/i.test(gl.renderer || "");

(async () => {
  const rep = { date: new Date().toISOString(), seconds: SECONDS, viewport: [W, H], attempts: [], runs: [] };
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  const unpaced = ["--disable-frame-rate-limit", "--disable-gpu-vsync"];
  const configs = [
    { label: "headless-shell", opts: { headless: true, args: metal } },
    { label: "chromium-new-headless", opts: { headless: true, channel: "chromium", args: metal } },
  ];
  let chosen = null;
  for (const c of configs) {
    try {
      const r = await tryLaunch(c.opts);
      rep.attempts.push({ label: c.label, ...r.gl, real_gpu: isRealGpu(r.gl) });
      console.log("attempt", c.label, JSON.stringify(r.gl));
      await r.browser.close();
      if (isRealGpu(r.gl)) { chosen = c; break; }
    } catch (e) {
      rep.attempts.push({ label: c.label, error: String(e).slice(0, 400) });
      console.log("attempt", c.label, "error", String(e).slice(0, 400));
    }
  }
  if (!chosen) {
    rep.verdict = "no real GPU in headless Chromium: no frame-time number (software rendering is not a GPU reading)";
    fs.mkdirSync(path.dirname(OUT), { recursive: true });
    fs.writeFileSync(OUT, JSON.stringify(rep, null, 1));
    console.log(rep.verdict);
    process.exit(2);
  }
  const mock = await startMock();
  const url = `http://127.0.0.1:${mock.port}/?ui=0`;
  try {
    for (const pacing of ["paced", "unpaced"]) {
      const args = pacing === "unpaced" ? [...chosen.opts.args, ...unpaced] : chosen.opts.args;
      const browser = await chromium.launch({ ...chosen.opts, args });
      const page = await (await browser.newContext({ viewport: { width: W, height: H } })).newPage();
      await page.goto(url);
      await page.waitForFunction(() => window.__squishy && window.__squishy.connectionState === "ready"
        && window.__squishy.getMetrics().snapshotsReceived >= 5, null, { timeout: 30000 });
      const renderer = await page.evaluate(() => window.__squishy.renderer);
      await page.waitForTimeout(3000);                       // warm-up: shaders, first impacts
      const scene = await measure(page, SECONDS, false);
      const reel = await measure(page, SECONDS, true);
      rep.runs.push({ pacing, renderer, default_scene: scene, feel_reel: reel });
      console.log(pacing, "renderer", JSON.stringify(renderer));
      console.log(pacing, "default scene rAF ms", JSON.stringify(scene.raf_ms), "client", JSON.stringify(scene.client));
      console.log(pacing, "feel reel rAF ms", JSON.stringify(reel.raf_ms), "client", JSON.stringify(reel.client));
      await browser.close();
    }
  } finally {
    mock.proc.kill("SIGTERM");
  }
  rep.verdict = "ok";
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(rep, null, 1));
})().catch((e) => { console.error(e); process.exit(1); });
