// The web preview on a real GPU: a test job for a helper computer (scripts/mac_job.py).
//
// It opens the preview page at --url in Playwright's Chromium with the real GPU, waits until the in-browser
// server is ready, grabs and throws Boop with the mouse, and records: the WebGL renderer, the time to ready,
// the worker's tick rate and tick cost, the frame intervals, and the console errors. It writes a screenshot.
// This is NOT a gate of the build: it is a reading of the stand-in physics on one computer.
//
//   node preview_live.cjs --url https://<user>.github.io/<repo>/ --seconds 12 --out out/preview_live.json
"use strict";

const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const URL_ = arg("--url", "");
const SECONDS = Number(arg("--seconds", "12"));
const OUT = arg("--out", "out/preview_live.json");
const W = Number(arg("--width", "1280"));
const H = Number(arg("--height", "720"));

function pct(sorted, p) {
  return sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))] : null;
}

(async () => {
  if (!URL_) throw new Error("--url is required");
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  const rep = { url: URL_, width: W, height: H, console_errors: [], failed_requests: [] };
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  const browser = await chromium.launch({ headless: true, channel: "chromium", args: metal });
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  page.on("console", (m) => { if (m.type() === "error") rep.console_errors.push(m.text().slice(0, 300)); });
  page.on("pageerror", (e) => rep.console_errors.push("pageerror: " + String(e).slice(0, 300)));
  page.on("requestfailed", (r) => rep.failed_requests.push(r.url().slice(0, 200)));
  rep.bad_responses = [];
  page.on("response", (r) => { if (r.status() >= 400) rep.bad_responses.push(r.status() + " " + r.url().slice(0, 200)); });
  const t0 = Date.now();
  await page.goto(URL_, { waitUntil: "domcontentloaded", timeout: 60000 });
  rep.renderer = await page.evaluate(() => {
    const g = document.createElement("canvas").getContext("webgl2");
    if (!g) return null;
    const e = g.getExtension("WEBGL_debug_renderer_info");
    return e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : g.getParameter(g.RENDERER);
  });
  await page.waitForFunction(() => window.__squishy && window.__squishy.connectionState === "ready",
    null, { timeout: 240000 });
  rep.ready_wall_ms = Date.now() - t0;
  rep.preview = await page.evaluate(() => ({
    open: window.__squishyPreview && window.__squishyPreview.socketOpenMs,
    ready: window.__squishyPreview && window.__squishyPreview.readyMs }));
  await page.waitForTimeout(2000);

  // Frame intervals during play.
  await page.evaluate(() => {
    window.__iv = []; let last = performance.now();
    const f = (t) => { window.__iv.push(t - last); last = t; requestAnimationFrame(f); };
    requestAnimationFrame((t) => { last = t; requestAnimationFrame(f); });
  });

  // Grab Boop at the centre of its screen bounds, lift it, and throw it to the right.
  const b0 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
  rep.bounds_before = b0;
  if (b0) {
    const torso = (b0.parts && b0.parts.torso) || { x: b0.cx, y: b0.cy };
    const cx = torso.x, cy = torso.y;
    await page.mouse.move(cx, cy);
    await page.mouse.down();
    for (let i = 1; i <= 20; i++) { await page.mouse.move(cx, cy - 8 * i); await page.waitForTimeout(16); }
    rep.bounds_lifted = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    for (let i = 1; i <= 8; i++) { await page.mouse.move(cx + 45 * i, cy - 160); await page.waitForTimeout(16); }
    await page.mouse.up();
    await page.waitForTimeout(600);
    rep.bounds_thrown = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
  }
  await page.waitForTimeout(Math.max(0, SECONDS * 1000 - 3000));
  await page.screenshot({ path: path.join(path.dirname(OUT), "preview_live.png") });

  const iv = (await page.evaluate(() => window.__iv)).slice(5).sort((a, b) => a - b);
  rep.frames = { n: iv.length, p50_ms: pct(iv, 0.5), p95_ms: pct(iv, 0.95), p99_ms: pct(iv, 0.99),
    over_33ms: iv.filter((x) => x > 33.4).length };
  const perf = await page.evaluate(() => (window.__squishyPreview && window.__squishyPreview.perfHistory) || []);
  rep.worker = perf.slice(-5);
  rep.metrics = await page.evaluate(() => window.__squishy.getMetrics());
  rep.label_visible = await page.evaluate(() => document.body.innerText.includes("stand-in physics"));
  await browser.close();
  rep.real_gpu = !!rep.renderer && !/swiftshader|llvmpipe|software/i.test(rep.renderer);
  fs.writeFileSync(OUT, JSON.stringify(rep, null, 1));
  console.log(JSON.stringify({ renderer: rep.renderer, ready_wall_ms: rep.ready_wall_ms, frames: rep.frames,
    worker_last: rep.worker[rep.worker.length - 1], errors: rep.console_errors.length,
    failed: rep.failed_requests.length, bad: rep.bad_responses, label: rep.label_visible }));
})().catch((e) => { console.error(String(e && e.stack || e)); process.exit(1); });
