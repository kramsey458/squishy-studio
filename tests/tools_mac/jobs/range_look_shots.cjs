"use strict";
/**
 * The Range's look on a real GPU: pictures and frame times. A job for the Mac lab
 * (scripts/mac_job.py, Chromium with Metal). A software renderer is refused: its pictures are not
 * what a player sees.
 *
 *   node tests/tools_mac/jobs/range_look_shots.cjs --out out --python python [--mode shots|times|all]
 *        [--size 1920x1080] [--tag after]
 *
 * It enters as a player does: the play room first, then the Range. Pictures (PNG, the page as
 * shown, at --size):
 *   room               the play room before the Range
 *   room_after         the play room after the Range (the look must leave it as it was)
 *   s1_launcher        stage 1, Boop in the launcher
 *   s1_aim             stage 1, a held pull (a real mouse drag)
 *   s1_wide            stage 1, the whole rig (Tab held)
 *   s1_hit_0..3        stage 1, the door breaks (the frames after the break)
 *   s1_after           stage 1, the debris at rest
 *   s2_launcher, s2_wide, s2_hit_0..3    stage 2, the glass roof
 *   s3..s6_wide        the other stages, the whole rig
 *   boop_<material>    a close view of Boop in each material (the look's test hook)
 *   q_low, q_medium, q_high             the same launcher frame at each quality level
 * Frame times (--mode times): the page runs with no frame limit, so the interval between two
 * frames is the cost of a frame. For each quality level: p50 and p95 at the launcher, in the
 * whole-rig view and in a flight, with the draw calls. Written to OUT/look_times.json.
 */

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const OUT_DIR = arg("--out", "out");
const PY = arg("--python", "python");
const MODE = arg("--mode", "all");
const TAG = arg("--tag", "");
const [W, H] = arg("--size", "1920x1080").split("x").map(Number);
const SECONDS = Number(arg("--seconds", "6"));
// --soft: a CPU renderer, only to find page errors before a job on a real GPU. Its pictures and
// times are not evidence of the look.
const SOFT = process.argv.includes("--soft");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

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
  const pidPath = path.join(OUT_DIR, "look_server.json");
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
    await sleep(150);
  }
  proc.kill("SIGTERM");
  throw new Error(`the server did not start: ${logs.slice(-2000)}`);
}

async function launchBrowser(unpaced) {
  const args = SOFT
    ? ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
    : ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  if (unpaced) args.push("--disable-frame-rate-limit", "--disable-gpu-vsync");
  let last = null;
  for (const opts of [{ headless: true, args }, { headless: true, channel: "chromium", args }]) {
    try {
      return await chromium.launch(opts);
    } catch (e) {
      last = e;
    }
  }
  throw last;
}

function stats(dts) {
  if (!dts.length) return { n: 0 };
  const s = dts.slice().sort((a, b) => a - b);
  const q = (p) => s[Math.min(s.length - 1, Math.floor((s.length - 1) * p + 0.5))];
  const r = (v) => Math.round(v * 100) / 100;
  return { n: s.length, p50_ms: r(q(0.5)), p95_ms: r(q(0.95)), p99_ms: r(q(0.99)), max_ms: r(s[s.length - 1]) };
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

async function waitFor(page, expr, ms) {
  await page.waitForFunction(expr, null, { timeout: ms, polling: 30 });
}

const R = (page) => page.evaluate(() => window.__squishyRange.getState());
const send = (page, c) => page.evaluate((x) => window.__squishy.sendCommand(x), c);
const KITS = [
  {},
  { helmet: 1 },
  { helmet: 1, kneepads: 1, sling: 1, cannon: 1 },
  { helmet: 1, kneepads: 1, sling: 1, cannon: 2, chestpad: 1 },
  { helmet: 2, kneepads: 1, sling: 1, cannon: 2, chestpad: 1 },
  { helmet: 2, kneepads: 2, sling: 1, cannon: 3, chestpad: 2 },
];
const CLEAR = [
  ["sling", 0.7, 20],
  ["sling", 0.7, 65],
  ["cannon", 0.8, 20],
  ["cannon", 0.8, 12],
  ["cannon", 0.8, -6],
  ["cannon", 0.9, 5],
];

async function openPage(browser, port) {
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  // On a CPU renderer the look is off by itself: the --soft pass asks for it by the address
  await page.goto(`http://127.0.0.1:${port}/${SOFT ? "?look=low" : ""}`, { waitUntil: "domcontentloaded" });
  await waitFor(page, "() => window.__squishy && window.__squishy.connectionState === 'ready'", 30000);
  await waitFor(page, "() => window.__squishyRange && document.getElementById('btn-range')", 10000);
  const renderer = await page.evaluate(() => window.__squishy.renderer);
  if (!SOFT && /swiftshader|llvmpipe|software/i.test(`${renderer.renderer} ${renderer.vendor}`)) {
    throw new Error(`a software renderer (${renderer.renderer}): its pictures and times are not valid`);
  }
  return { ctx, page, errors, renderer };
}

async function stage(page, level) {
  const [launcher] = CLEAR[level];
  await send(page, { cmd: "range_kit", sling: 0, cannon: 0, helmet: 0, kneepads: 0, chestpad: 0, ...KITS[level], open: 6 });
  await sleep(250);
  await send(page, { cmd: "range_level", level, launcher });
  await sleep(300);
  await page.keyboard.press("Shift"); // a key skips the stage's opening frame
  await waitFor(page, "() => { const s = window.__squishyRange.getState(); return s.phase === 'room' && s.intro === 'done' && s.seat.mode === 'seat'; }", 15000);
  await sleep(700);
}

const shot = (page, name) => page.screenshot({ path: path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}${name}.png`) });

async function wide(page, name) {
  await page.keyboard.down("Tab");
  await sleep(500);
  await shot(page, name);
  await page.keyboard.up("Tab");
  await sleep(300);
}

async function hit(page, level, name) {
  const [, pull, angle] = CLEAR[level];
  const b0 = (await R(page)).breaks;
  await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, angle]);
  await page.waitForFunction((n) => window.__squishyRange.getState().breaks > n, b0, { timeout: 12000, polling: "raf" }).catch(() => {});
  for (let k = 0; k < 4; k++) await shot(page, `${name}_hit_${k}`);
  await waitFor(page, "() => window.__squishyRange.getState().phase === 'tally'", 20000).catch(() => {});
  await sleep(600);
  await shot(page, `${name}_after`);
  await page.click("#btn-range-again").catch(() => {});
  await sleep(600);
}

async function shots(port, report) {
  const browser = await launchBrowser(false);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    await sleep(1500);
    await shot(page, "room");
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(400);
    const hasLook = await page.evaluate(() => Boolean(window.__squishyLook));
    report.look = hasLook ? await page.evaluate(() => window.__squishyLook.stats()) : null;

    // Stage 1
    await stage(page, 0);
    await shot(page, "s1_launcher");
    // A held pull by a real mouse drag: back and down from Boop (the sling's aim)
    const pts = await page.evaluate(() => window.__squishyRange.screenPoints());
    const bx = pts.boop.x;
    const by = pts.boop.y;
    await page.mouse.move(bx, by);
    await page.mouse.down();
    await page.mouse.move(bx - 0.55 * pts.fullPx, by + 0.2 * pts.fullPx, { steps: 8 });
    await sleep(350);
    await shot(page, "s1_aim");
    await page.mouse.click(bx, by, { button: "right" }).catch(() => {});
    await page.mouse.up();
    await sleep(200);
    await page.click("#btn-range-again").catch(() => {});
    await stage(page, 0);
    await wide(page, "s1_wide");
    await hit(page, 0, "s1");

    // Stage 2
    await stage(page, 1);
    await shot(page, "s2_launcher");
    await wide(page, "s2_wide");
    await hit(page, 1, "s2");

    // The other stages: the whole rig and the launcher
    for (const level of [2, 3, 4, 5]) {
      await stage(page, level);
      await shot(page, `s${level + 1}_launcher`);
      await wide(page, `s${level + 1}_wide`);
    }

    // Boop close, in each material (the look's test hook holds a still close view)
    await stage(page, 0);
    if (hasLook) {
      const mats = [
        ["gummy", 1],
        ["dough", 3],
        ["rubber", 2],
        ["jelly", 0],
      ];
      for (const [name, id] of mats) {
        await send(page, { cmd: "set_preset", preset: id });
        await sleep(500);
        await page.evaluate(() => window.__squishyLook.closeup(true));
        await sleep(400);
        await shot(page, `boop_${name}`);
        await page.evaluate(() => window.__squishyLook.closeup(false));
      }
      await send(page, { cmd: "set_preset", preset: 1 });
      await sleep(400);
      for (const q of ["low", "medium", "high"]) {
        await page.evaluate((x) => window.__squishyLook.setQuality(x), q);
        await sleep(900);
        await shot(page, `q_${q}`);
        await wide(page, `q_${q}_wide`);
      }
      await page.evaluate(() => window.__squishyLook.setQuality("medium"));
    }
    // Back to the play room: the look must leave the room as it was
    await page.click("#btn-range-back").catch(() => {});
    await sleep(1500);
    await shot(page, "room_after");
    report.lookAfter = await page.evaluate(() => (window.__squishyLook ? window.__squishyLook.stats() : null));
    report.errors = errors;
  } finally {
    await browser.close();
  }
}

/** The cost of each part of the look: the frame time at stage 1's launcher with that part hidden. */
async function parts(port, report) {
  const browser = await launchBrowser(true);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    report.soft = SOFT;
    await sleep(1000);
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(600);
    report.start = await page.evaluate(() => window.__squishyLook.stats());
    const out = {};
    for (const q of ["low", "medium"]) {
      await page.evaluate((x) => window.__squishyLook.setQuality(x), q);
      await stage(page, 0);
      await sleep(800);
      const row = { all: stats(await frames(page, "false", SECONDS * 1000)) };
      for (const name of ["sky", "clouds", "far", "flats", "grass", "world", "shadow"]) {
        await page.evaluate((n) => window.__squishyLook.part(n, false), name);
        await sleep(400);
        row[`no_${name}`] = stats(await frames(page, "false", SECONDS * 1000));
        await page.evaluate((n) => window.__squishyLook.part(n, true), name);
      }
      out[q] = row;
    }
    report.parts = out;
    report.errors = errors;
  } finally {
    await browser.close();
  }
}

/** A short pass for page errors: stage 1 (the launcher, the whole rig, a break) and stage 2. */
async function smoke(port, report) {
  const browser = await launchBrowser(false);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    report.soft = SOFT;
    await sleep(1000);
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(400);
    await stage(page, 0);
    report.look = await page.evaluate(() => (window.__squishyLook ? window.__squishyLook.stats() : null));
    await shot(page, "s1_launcher");
    await wide(page, "s1_wide");
    await hit(page, 0, "s1");
    await stage(page, 1);
    await shot(page, "s2_launcher");
    if (report.look) {
      await page.evaluate(() => window.__squishyLook.closeup(true));
      await sleep(400);
      await shot(page, "boop_close");
      await page.evaluate(() => window.__squishyLook.closeup(false));
    }
    await page.click("#btn-range-back").catch(() => {});
    await sleep(800);
    await shot(page, "room_after");
    report.errors = errors;
  } finally {
    await browser.close();
  }
}

async function times(port, report) {
  const browser = await launchBrowser(true);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(400);
    const hasLook = await page.evaluate(() => Boolean(window.__squishyLook));
    const out = {};
    for (const q of hasLook ? ["low", "medium", "high"] : ["main"]) {
      if (hasLook) await page.evaluate((x) => window.__squishyLook.setQuality(x), q);
      const row = {};
      for (const level of [0, 5]) {
        await stage(page, level);
        await sleep(500);
        const still = stats(await frames(page, "false", SECONDS * 1000));
        await page.keyboard.down("Tab");
        await sleep(500);
        const wideT = stats(await frames(page, "false", SECONDS * 1000));
        await page.keyboard.up("Tab");
        await sleep(300);
        const [, pull, angle] = CLEAR[level];
        await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, angle]);
        await waitFor(page, "() => window.__squishyRange.getState().phase === 'flight'", 5000).catch(() => {});
        const flight = stats(await frames(page, "window.__squishyRange.getState().phase !== 'flight'", 15000));
        await waitFor(page, "() => window.__squishyRange.getState().phase === 'tally'", 20000).catch(() => {});
        const draw = await page.evaluate(() => (window.__squishyLook ? window.__squishyLook.stats() : null));
        row[`stage${level + 1}`] = { launcher: still, wide: wideT, flight, draw };
        await page.click("#btn-range-again").catch(() => {});
        await sleep(500);
      }
      out[q] = row;
    }
    report.times = out;
    report.size = `${W}x${H}`;
    report.errors_times = errors;
  } finally {
    await browser.close();
  }
}

async function main() {
  const { proc, port } = await startServer();
  const report = { tag: TAG, size: `${W}x${H}` };
  try {
    if (MODE === "smoke") await smoke(port, report);
    if (MODE === "parts") await parts(port, report);
    if (MODE === "shots" || MODE === "all") await shots(port, report);
    if (MODE === "times" || MODE === "all") await times(port, report);
  } finally {
    proc.kill("SIGTERM");
    fs.writeFileSync(path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}look_${MODE}.json`), JSON.stringify(report, null, 1));
  }
  console.log(JSON.stringify(report, null, 1));
  const errs = (report.errors || []).concat(report.errors_times || []);
  return errs.length ? 1 : 0;
}

main().then(
  (code) => process.exit(code),
  (e) => {
    console.error(e);
    process.exit(2);
  }
);
