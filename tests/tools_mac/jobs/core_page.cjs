// The page with and without the compiled soft-body core, on a Mac: a test job for the Mac lab (scripts/mac_job.py).
//
// It serves two builds of the web preview (scripts/build_preview.py --out ROOT/NAME) on loopback and opens each one
// in turns in a new headless Chromium (Metal through ANGLE; it stops when the renderer is not the GPU). In each turn:
// the load (navigation to the first drawn frame), 4 s at rest in the room, the Range's open (the button to the stage
// at rest, then 2.5 s: its frames), and the stage 5 knock-out flight of tests/e2e/perf_check.py (the cannon at full
// power, no armour, 0.9 of the pull 6 degrees down) until the card: the worker's 1 s real-time reports. The probe,
// the save and the gates come from perf_check.py (--probe: a JSON file of INIT_JS, SAVE, GATES, LAUNCH_REPORTS).
// This is NOT the gate of the build: the numbers are from the Mac, not from the owner's PC.
//
//   node core_page.cjs --root pages --order main,core,main,core --probe pages/probe.json --out out/page.json
"use strict";

const { chromium } = require("playwright");
const http = require("http");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const ROOT = path.resolve(arg("--root", "pages"));
const ORDER = arg("--order", "main,core,main,core").split(",");
const PROBE = JSON.parse(fs.readFileSync(arg("--probe", "pages/probe.json"), "utf8"));
const OUT = arg("--out", "out/page.json");
const W = Number(arg("--width", "1600"));
const H = Number(arg("--height", "900"));
const VSYNC = 1000 / 60;
const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8", ".json": "application/json", ".py": "text/x-python; charset=utf-8", ".svg": "image/svg+xml",
  ".png": "image/png", ".wasm": "application/wasm" };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function serve() {
  const srv = http.createServer((req, res) => {
    let rel = decodeURIComponent(req.url.split("?")[0]);
    if (rel.endsWith("/")) rel += "index.html";
    const f = path.resolve(ROOT, "." + rel);
    if (!f.startsWith(ROOT + path.sep) || !fs.existsSync(f) || !fs.statSync(f).isFile()) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.writeHead(200, { "Content-Type": TYPES[path.extname(f).toLowerCase()] || "application/octet-stream", "Cache-Control": "no-store" });
    fs.createReadStream(f).pipe(res);
  });
  return new Promise((resolve) => srv.listen(0, "127.0.0.1", () => resolve(srv)));
}

function pct(xs, q) {
  if (!xs.length) return null;
  const s = xs.slice().sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.max(0, Math.round(q * (s.length - 1))))];
}
const r1 = (x) => (x === null || x === undefined ? null : Math.round(x * 10) / 10);
const r3 = (x) => Math.round(x * 1000) / 1000;

function frameStats(fr) {
  const iv = fr.slice(1).map((b, i) => b - fr[i]);
  if (!iv.length) return { n: 0 };
  const span = (fr[fr.length - 1] - fr[0]) / 1000;
  return { n: iv.length, fps: r1(iv.length / span), p50: r1(pct(iv, 0.5)), p95: r1(pct(iv, 0.95)), max: r1(Math.max(...iv)),
    over33: iv.filter((x) => x > 33.4).length, p95_frames: Math.round((pct(iv, 0.95) / VSYNC) * 100) / 100 };
}

function summarize(win) {
  const w = win.worker;
  const L = PROBE.LAUNCH_REPORTS;
  return { secs: r1((win.t1 - win.t0) / 1000), frames: frameStats(win.frames),
    worker: w.length ? { realtime: r3(w.reduce((a, x) => a + x.realtime_ratio, 0) / w.length),
      realtime_min: r3(Math.min(...w.map((x) => x.realtime_ratio))), launch_min: r3(Math.min(...w.slice(0, L).map((x) => x.realtime_ratio))),
      cruise_min: w.length > L ? r3(Math.min(...w.slice(L).map((x) => x.realtime_ratio))) : null,
      tick_ms_p95: r1(Math.max(...w.map((x) => x.tick_ms_p95))), per_s: w.map((x) => r3(x.realtime_ratio)),
      soft_core: w.some((x) => x.soft_core) } : null };
}

async function turn(browser, port, name) {
  const ctx = await browser.newContext({ viewport: { width: W, height: H } });
  await ctx.addInitScript({ content: PROBE.INIT_JS });
  await ctx.addInitScript({ content: "((s) => { try { for (const k of Object.keys(s)) if (localStorage.getItem(k) === null) localStorage.setItem(k, s[k]); } catch (e) {} })("
    + JSON.stringify(PROBE.SAVE) + ");" });
  const pg = await ctx.newPage();
  const out = { build: name, errors: [] };
  pg.on("pageerror", (e) => out.errors.push(("pageerror: " + e).slice(0, 300)));
  pg.on("console", (m) => { if (m.type() === "error") out.errors.push(("console: " + m.text()).slice(0, 300)); });
  const st = () => pg.evaluate(() => { const s = window.__squishyRange.getState(); return { on: s.on, phase: s.phase, level: s.level }; });
  const waitState = async (pred, secs) => {
    const t0 = Date.now();
    while (Date.now() - t0 < secs * 1000) { if (pred(await st())) return true; await sleep(100); }
    return false;
  };
  const record = async (secs, until) => {
    await pg.evaluate(() => window.__perfProbe.start(false));
    const t0 = Date.now();
    while (Date.now() - t0 < secs * 1000) { await sleep(150); if (until && until(await st())) break; }
    return summarize(await pg.evaluate(() => window.__perfProbe.stop()));
  };
  const show = async (sel) => {
    const loc = pg.locator(sel);
    if ((await loc.count()) && (await loc.first().isVisible())) return true;
    const pb = pg.locator("#btn-range-loadout");
    if ((await pb.count()) && (await pb.first().isVisible())) { await pb.first().click(); await sleep(500); }
    return Boolean((await loc.count()) && (await loc.first().isVisible()));
  };
  try {
    const t0 = Date.now();
    await pg.goto(`http://127.0.0.1:${port}/${name}/index.html`, { waitUntil: "commit" });
    await pg.waitForFunction(() => window.__perfProbe && window.__perfProbe.firstDrawn !== null && window.__perfProbe.overlayHidden !== null,
      null, { timeout: 240000, polling: 100 });
    out.load_s = r1((Date.now() - t0) / 1000);
    out.renderer = await pg.evaluate(() => { const g = document.createElement("canvas").getContext("webgl2");
      const e = g && g.getExtension("WEBGL_debug_renderer_info"); return g ? String(e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : g.getParameter(g.RENDERER)) : null; });
    if (!/apple/i.test(out.renderer || "") || /swiftshader|software|llvmpipe/i.test(out.renderer || "")) throw new Error("not the GPU: " + out.renderer);
    await sleep(3000);
    out.room_rest = await record(4.0);
    await pg.evaluate(() => window.__perfProbe.start(false));
    const t1 = Date.now();
    await pg.click("#btn-range");
    await pg.waitForFunction(() => { const s = window.__squishyRange.getState(); return s.on && s.phase === "room"; }, null, { timeout: 60000, polling: 50 });
    out.range_open_s = r1((Date.now() - t1) / 1000);
    await sleep(2500);
    out.range_open = summarize(await pg.evaluate(() => window.__perfProbe.stop()));
    out.range_rest = await record(4.0);
    // The stage 5 knock-out (perf_check.ko_flight)
    await pg.click("#btn-range-stages", { timeout: 5000 });
    await sleep(500);
    await pg.click("#btn-range-stage-5", { timeout: 5000 });
    await waitState((s) => s.level === 4 && s.phase === "room", 15);
    await sleep(1500);
    if (await show("#btn-range-cannon")) {
      await pg.click("#btn-range-cannon");
      await waitState((s) => s.phase === "room", 10);
      await pg.keyboard.press("Escape");
      await sleep(1000);
    }
    for (const key of ["helmet", "kneepads", "chestpad"]) await pg.evaluate((c) => window.__squishy.sendCommand(c), { cmd: "range_equip", key, level: 0 });
    await sleep(1000);
    const sp = await pg.evaluate(() => window.__squishyRange.screenPoints());
    const x0 = Number(sp.boop.x), y0 = Number(sp.boop.y);
    const len = 0.9 * Number(sp.dragPx || sp.fullPx || 300);
    const a = (-6 * Math.PI) / 180;
    const ex = x0 - Math.cos(a) * len, ey = y0 + Math.sin(a) * len;
    await pg.mouse.move(x0, y0);
    await pg.mouse.down();
    for (let k = 1; k <= 18; k++) { await pg.mouse.move(x0 + ((ex - x0) * k) / 18, y0 + ((ey - y0) * k) / 18); await sleep(16); }
    await sleep(500);
    await pg.mouse.up();
    out.s5_ko_flight = await record(25.0, (s) => s.phase === "tally");
    out.s5_ko_result = await pg.evaluate(() => { const r = window.__squishyRange.getState().lastRun; return r ? { result: r.result, why: r.why } : null; });
  } catch (e) {
    out.error = String(e).slice(0, 400);
  } finally {
    await ctx.close();
  }
  return out;
}

(async () => {
  const srv = await serve();
  const port = srv.address().port;
  const rep = { date: new Date().toISOString(), viewport: [W, H], vsync_ms: VSYNC, gates: PROBE.GATES, turns: [] };
  try {
    for (const name of ORDER) {
      const browser = await chromium.launch({ headless: true, channel: "chromium", args: metal });
      try {
        const t = await turn(browser, port, name);
        rep.turns.push(t);
        const ko = t.s5_ko_flight && t.s5_ko_flight.worker;
        console.log(JSON.stringify({ build: name, load_s: t.load_s, range_open_s: t.range_open_s,
          range_open_p95: t.range_open && t.range_open.frames.p95, range_open_max: t.range_open && t.range_open.frames.max,
          ko_launch_min: ko && ko.launch_min, ko_per_s: ko && ko.per_s, soft_core: ko && ko.soft_core, result: t.s5_ko_result,
          error: t.error || null, errors: t.errors.length }));
      } finally {
        await browser.close();
      }
      fs.mkdirSync(path.dirname(OUT), { recursive: true });
      fs.writeFileSync(OUT, JSON.stringify(rep, null, 1));
    }
  } finally {
    srv.close();
  }
  process.exit(rep.turns.some((t) => t.error) ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
