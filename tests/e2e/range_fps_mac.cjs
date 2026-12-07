"use strict";
/**
 * The Range page's frame rate on a real GPU (proof 2 of docs/RANGE.md section 9: 60 frames a second).
 * For the Mac lab (Metal Chromium) through scripts/mac_job.py; headless SwiftShader on the PC is not
 * valid for a frame rate.
 *
 *   node tests/e2e/range_fps_mac.cjs OUT_DIR PYTHON
 *
 * Starts `python -m server`, opens the page at 1280x720 and 1920x1080, enters the Range, and flies
 * the clear launch of stages 1, 3 and 6 (the proof kit by the test hook `range_kit`). It records the
 * frame intervals while Boop is in flight and while he stands at the launcher, and writes
 * OUT_DIR/range_fps.json, with the stand-in's snapshots a second in each flight. Exit code 0 when the
 * median frame rate in flight and the snapshot rate are 57 or more at both sizes, with 0 errors.
 */

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const OUT_DIR = process.argv[2] || "out";
const PY = process.argv[3] || "python";

// The clear launches of the proof (server/range_levels.py, tests.clear and tests.kit)
const RUNS = [
  { level: 0, launcher: "sling", pull: 0.85, angle: 20, kit: {} },
  { level: 2, launcher: "cannon", pull: 0.8, angle: 14, kit: { helmet: 1, kneepads: 1, sling: 1, cannon: 1 } },
  { level: 5, launcher: "cannon", pull: 0.9, angle: 5, kit: { helmet: 2, kneepads: 2, sling: 1, cannon: 3, chestpad: 2 } },
];

function getJson(url) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: 1500 }, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => (res.statusCode === 200 ? resolve(body) : reject(new Error(`HTTP ${res.statusCode}`))));
    });
    req.on("error", reject);
    req.on("timeout", () => {
      req.destroy();
      reject(new Error("timeout"));
    });
  });
}

async function startServer() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const pidPath = path.join(OUT_DIR, "range_server.json");
  try {
    fs.unlinkSync(pidPath);
  } catch {
    // none yet
  }
  const proc = spawn(
    PY,
    ["-m", "server", "--port", "0", "--allow-no-origin", "--client-dir", "client", "--pid-file", pidPath, "--no-cmdlog", "--transport", "aiohttp"],
    { stdio: ["ignore", "pipe", "pipe"] }
  );
  let logs = "";
  proc.stdout.on("data", (d) => (logs += d.toString()));
  proc.stderr.on("data", (d) => (logs += d.toString()));
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    if (proc.exitCode !== null) throw new Error(`the server ended (${proc.exitCode}): ${logs.slice(-2000)}`);
    let port = 0;
    try {
      port = Number(JSON.parse(fs.readFileSync(pidPath, "utf8")).port) || 0;
    } catch {
      const m = logs.match(/127\.0\.0\.1:(\d+)/);
      if (m) port = Number(m[1]);
    }
    if (port > 0) {
      try {
        await getJson(`http://127.0.0.1:${port}/healthz`);
        return { proc, port };
      } catch {
        // not yet
      }
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  proc.kill("SIGTERM");
  throw new Error(`the server did not start: ${logs.slice(-2000)}`);
}

async function launchBrowser() {
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  let last = null;
  for (const opts of [{ headless: true, args: metal }, { headless: true, channel: "chromium", args: metal }]) {
    try {
      return await chromium.launch(opts);
    } catch (e) {
      last = e;
    }
  }
  throw last;
}

/** Frame intervals (ms) while ``until`` is false, at most ``maxMs``. */
function frames(page, untilExpr, maxMs) {
  return page.evaluate(
    ([expr, max]) =>
      new Promise((done) => {
        const t = [];
        const t0 = performance.now();
        const until = new Function(`return (${expr});`);
        const step = (now) => {
          t.push(now);
          if (now - t0 < max && !until()) requestAnimationFrame(step);
          else done(t.slice(1).map((v, i) => v - t[i]));
        };
        requestAnimationFrame(step);
      }),
    [untilExpr, maxMs]
  );
}

function stats(dts) {
  if (!dts.length) return { n: 0 };
  const s = dts.slice().sort((a, b) => a - b);
  const q = (p) => s[Math.min(s.length - 1, Math.floor((s.length - 1) * p))];
  const mean = dts.reduce((a, b) => a + b, 0) / dts.length;
  return { n: dts.length, fps_mean: +(1000 / mean).toFixed(1), fps_median: +(1000 / q(0.5)).toFixed(1), p95_ms: +q(0.95).toFixed(2), max_ms: +s[s.length - 1].toFixed(2) };
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitFor(page, expr, ms) {
  await page.waitForFunction(expr, null, { timeout: ms, polling: 50 });
}

async function main() {
  const { proc, port } = await startServer();
  const report = { sizes: {}, ok: true };
  const browser = await launchBrowser();
  try {
    for (const [w, h] of [
      [1280, 720],
      [1920, 1080],
    ]) {
      const tag = `${w}x${h}`;
      const ctx = await browser.newContext({ viewport: { width: w, height: h } });
      const page = await ctx.newPage();
      const errors = [];
      page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
      page.on("pageerror", (e) => errors.push(String(e)));
      await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: "domcontentloaded" });
      await waitFor(page, "() => window.__squishy && window.__squishy.connectionState === 'ready'", 30000);
      await waitFor(page, "() => window.__squishyRange && document.getElementById('btn-range')", 10000);
      const renderer = await page.evaluate(() => window.__squishy.renderer);
      const out = { renderer, runs: [], errors };
      const r = () => page.evaluate(() => window.__squishyRange.getState());
      const send = (c) => page.evaluate((x) => window.__squishy.sendCommand(x), c);
      if (!(await r()).on) await page.click("#btn-range");
      for (const run of RUNS) {
        await send({ cmd: "range_kit", sling: 0, cannon: 0, helmet: 0, kneepads: 0, chestpad: 0, ...run.kit, open: 6 });
        await sleep(300);
        await send({ cmd: "range_level", level: run.level, launcher: run.launcher });
        await sleep(300);
        await page.keyboard.press("Shift");
        await waitFor(page, "() => { const s = window.__squishyRange.getState(); return s.phase === 'room' && s.intro === 'done'; }", 15000);
        await sleep(400);
        const still = stats(await frames(page, "false", 2000));
        await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [run.pull, run.angle]);
        await waitFor(page, "() => window.__squishyRange.getState().phase === 'flight'", 5000);
        const snaps = () => page.evaluate(() => [window.__squishy.getMetrics().snapshotsReceived, performance.now()]);
        const [n0, t0] = await snaps();
        const flight = stats(await frames(page, "window.__squishyRange.getState().phase !== 'flight'", 15000));
        const [n1, t1] = await snaps();
        flight.stand_in_snapshots_per_s = +((n1 - n0) / ((t1 - t0) / 1000)).toFixed(1);
        await waitFor(page, "() => window.__squishyRange.getState().phase === 'tally'", 20000);
        const last = (await r()).lastRun || {};
        out.runs.push({ level: run.level + 1, launcher: run.launcher, result: last.result, still, flight });
        await page.click("#btn-range-again").catch(() => {});
        await sleep(500);
      }
      const fl = out.runs.map((x) => x.flight.fps_median || 0);
      out.flight_fps_median_min = Math.min(...fl);
      out.stand_in_snapshots_per_s_min = Math.min(...out.runs.map((x) => x.flight.stand_in_snapshots_per_s || 0));
      out.ok = out.flight_fps_median_min >= 57 && out.stand_in_snapshots_per_s_min >= 57 && errors.length === 0;
      report.sizes[tag] = out;
      report.ok = report.ok && out.ok;
      await page.screenshot({ path: path.join(OUT_DIR, `range_fps_${tag}.png`) });
      await ctx.close();
    }
  } finally {
    await browser.close();
    proc.kill("SIGTERM");
  }
  fs.writeFileSync(path.join(OUT_DIR, "range_fps.json"), JSON.stringify(report, null, 1));
  console.log(JSON.stringify(report, null, 1));
  return report.ok ? 0 : 1;
}

main().then(
  (code) => process.exit(code),
  (e) => {
    console.error(e);
    process.exit(2);
  }
);
