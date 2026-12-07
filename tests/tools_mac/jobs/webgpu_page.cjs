// The experimental WebGPU page of a built preview on a real GPU: a check job for a helper computer.
//
// It serves the folder --dir, opens webgpu.html in Playwright's Chromium with WebGPU on, waits until the
// solver worker is ready, grabs and throws Boop, and records: the backend name, the label, the licence
// links, the frame intervals, the worker's proof object and the console errors.
// This is NOT a gate of the build: it is an independent look at the page that the port's own verifier checks.
//
//   node webgpu_page.cjs --dir dist/preview --out out/webgpu_page.json
"use strict";

const { chromium } = require("playwright");
const fs = require("fs");
const http = require("http");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const DIR = path.resolve(arg("--dir", "dist/preview"));
const OUT = arg("--out", "out/webgpu_page.json");
const MIME = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".bin": "application/octet-stream", ".wasm": "application/wasm",
  ".png": "image/png", ".svg": "image/svg+xml", ".txt": "text/plain", ".py": "text/plain" };

function serve() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      let rel = decodeURIComponent(req.url.split("?")[0]);
      if (rel.endsWith("/")) rel += "index.html";
      const file = path.join(DIR, rel);
      if (!file.startsWith(DIR) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        res.writeHead(404); res.end("not found"); return;
      }
      res.writeHead(200, { "Content-Type": MIME[path.extname(file)] || "application/octet-stream" });
      fs.createReadStream(file).pipe(res);
    });
    srv.listen(0, "127.0.0.1", () => resolve({ srv, base: `http://127.0.0.1:${srv.address().port}` }));
  });
}

function pct(sorted, p) {
  return sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))] : null;
}

(async () => {
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  const { srv, base } = await serve();
  const rep = { dir: path.basename(DIR), console_errors: [], bad_responses: [] };
  const args = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"];
  const browser = await chromium.launch({ headless: true, args });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    page.on("console", (m) => { if (m.type() === "error") rep.console_errors.push(m.text().slice(0, 300)); });
    page.on("pageerror", (e) => rep.console_errors.push("pageerror: " + String(e).slice(0, 300)));
    page.on("response", (r) => { if (r.status() >= 400) rep.bad_responses.push(r.status() + " " + r.url().slice(-80)); });
    const t0 = Date.now();
    await page.goto(base + "/webgpu.html", { waitUntil: "domcontentloaded", timeout: 60000 });
    rep.has_webgpu = await page.evaluate(() => Boolean(navigator.gpu));
    await page.waitForFunction(() => window.__squishy && window.__squishy.connectionState === "ready",
      null, { timeout: 180000 });
    rep.ready_wall_ms = Date.now() - t0;
    rep.backend = await page.evaluate(() => window.__squishy.hello && window.__squishy.hello.backend);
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
    await page.waitForTimeout(1500);
    await page.evaluate(() => {
      window.__iv = []; let last = performance.now();
      const f = (t) => { window.__iv.push(t - last); last = t; requestAnimationFrame(f); };
      requestAnimationFrame(f);
    });
    const b0 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    rep.bounds_before = b0 && { cx: Math.round(b0.cx), cy: Math.round(b0.cy) };
    if (b0) {
      await page.mouse.move(b0.cx, b0.cy);
      await page.mouse.down();
      await page.mouse.move(b0.cx, b0.cy - 150, { steps: 10 });
      await page.waitForTimeout(400);
      await page.mouse.move(b0.cx + 380, b0.cy - 220, { steps: 4 });
      await page.mouse.up();
    }
    await page.waitForTimeout(6000);
    const b1 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    rep.bounds_after = b1 && { cx: Math.round(b1.cx), cy: Math.round(b1.cy) };
    const iv = (await page.evaluate(() => window.__iv)).slice(5).sort((a, b) => a - b);
    rep.frames = { n: iv.length, p50_ms: pct(iv, 0.5), p95_ms: pct(iv, 0.95), p99_ms: pct(iv, 0.99),
      over_33ms: iv.filter((x) => x > 33.4).length };
    rep.metrics = await page.evaluate(() => {
      const m = window.__squishy.getMetrics();
      return { fps: m.fps, nVerts: m.nVerts, nTris: m.nTris, snapshotsReceived: m.snapshotsReceived };
    });
    rep.proof = await page.evaluate(() => {
      const p = window.__squishyWebGpu;
      return p ? JSON.parse(JSON.stringify(p, (k, v) => (typeof v === "function" ? undefined : v))) : null;
    });
    rep.finite = await page.evaluate(() => {
      const b = window.__squishy.getBodyScreenBounds(0);
      return Boolean(b) && [b.cx, b.cy, b.minX, b.maxX].every(Number.isFinite);
    });
    await page.screenshot({ path: path.join(path.dirname(OUT), "webgpu_page.png") });
  } finally {
    await browser.close();
    srv.close();
    fs.writeFileSync(OUT, JSON.stringify(rep, null, 2));
    console.log(JSON.stringify(rep, null, 2));
  }
})().catch((e) => { console.error(e); process.exit(1); });
