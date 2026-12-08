"use strict";
/**
 * The Range's look on a real GPU: pictures and frame times. A job for the Mac lab
 * (scripts/mac_job.py, Chromium with Metal). A software renderer is refused: its pictures are not
 * what a player sees.
 *
 *   node tests/tools_mac/jobs/range_look_shots.cjs --out out --python python [--mode shots|times|all]
 *        [--size 1920x1080] [--tag after]
 *
 * It enters as a player does: the play room first (a material other than the default one, by
 * --material), then the Range. Pictures (PNG, the page as shown, at --size), on Medium:
 *   room, room_after   the play room before and after the Range (the look must leave it as it was)
 *   settings           the Settings panel with the "Range Graphics" group
 *   sN_launcher        stage N, Boop in the launcher (N = 1 to 6)
 *   sN_pull_mid, sN_pull_full   a held pull of a half and of the whole (a real mouse drag), with
 *                      the aim arrow (stages 1, 2 and 3: the sling twice and the cannon)
 *   sN_wide            the whole rig (Tab held)
 *   sN_plan_out        the planning view, the wheel out to the stage's limit
 *   sN_pan_end, sN_pan_end_top, sN_pan_start_top   the planning view at the play size, at the
 *                      stage's end, at its top there, and at its top over the launcher
 *   sN_hit_0..3, sN_hit2_0..3, sN_after   the clear launch: four pictures at each goal in turn
 *                      (a break or the bell), and the debris at rest
 * The report has ``marks``: where Boop, each goal's board and the goal's sign are in a launcher
 * or pull picture, for the squint check (tests/tools_mac/squint.py).
 *   boop_<material>    a close view of Boop in each material (the look's test hook)
 *   q_low, q_medium, q_high (and _wide), q_low_s4   the quality levels
 * The report has the level that Auto took and the cost that it measured (``auto``).
 * Frame times (--mode times): the page runs with no frame limit, so the interval between two
 * frames is the cost of a frame. For each quality level: p50 and p95 at the launcher, in the
 * whole-rig view and in a flight, with the draw calls. Written to OUT/look_times.json.
 * A CPU renderer (--mode cpu --soft --looks off,soft): the frame times of the old look and of the
 * look's level for a page with no graphics driver, each on a page of its own.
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
// The material of the run (set_preset: 0 jelly, 1 gummy the default, 2 rubber, 3 dough)
const MATERIAL = Number(arg("--material", "3"));
// --quick: no planning views and no quality pictures (a round for the art of the play view)
const QUICK = process.argv.includes("--quick");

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

async function openPage(browser, port, look = SOFT ? "low" : "") {
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  // On a CPU renderer the look is off by itself: the --soft pass asks for it by the address
  await page.goto(`http://127.0.0.1:${port}/${look ? `?look=${look}` : ""}`, { waitUntil: "domcontentloaded" });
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
  // The new stage must be there before the wait for its launcher view. Rounds 11 to 14 did not
  // wait for it: on stages 3 to 6 the "launcher" picture was the stage's opening overview.
  await page.waitForFunction((n) => Number(window.__squishyRange.getState().level) === n, level, { timeout: 8000, polling: 50 }).catch(() => {});
  const home = "() => { const s = window.__squishyRange.getState(); return s.phase === 'room' && s.intro === 'done' && !s.overview && s.seat.mode === 'seat' && s.frames && Math.abs(s.frame.w - s.frames.launcher.w) < 0.05; }";
  for (let i = 0; i < 40; i++) {
    if (await page.evaluate(`(${home})()`)) break;
    await page.keyboard.press("Shift"); // a key skips the stage's opening frame
    await sleep(300);
  }
  await waitFor(page, home, 15000);
  await sleep(700);
}

const shot = (page, name) => page.screenshot({ path: path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}${name}.png`) });

/**
 * A picture with what the squint check needs (tests/tools_mac/squint.py): where Boop, each goal's
 * board and the goal's sign at the frame's edge are in the picture (pixels).
 */
async function shotAt(page, name, report) {
  await shot(page, name);
  const m = await page.evaluate(() => {
    const st = window.__squishyRange.getState();
    const lk = window.__squishyLook ? window.__squishyLook.stats() : null;
    const f = st.frame;
    const px = (x, y) => [((x - (f.cx - 0.5 * f.w)) / f.w) * window.innerWidth, (1 - (y - (f.cy - 0.5 * f.h)) / f.h) * window.innerHeight];
    const b = window.__squishyRange.screenPoints().boop;
    return {
      frame: f,
      level: st.level,
      overview: st.overview,
      boopPx: st.boopPx,
      boop: [b.x, b.y],
      goals: lk ? (lk.goals || []).filter((g) => !g.done).map((g) => px(g.x, g.y)) : [],
      sign: st.goalSign ? [st.goalSign.x + 15, st.goalSign.y + 15] : null,
      shade: lk ? lk.shade : null,
    };
  });
  report.marks = report.marks || {};
  report.marks[name] = m;
}

async function wide(page, name) {
  await page.keyboard.down("Tab");
  await sleep(500);
  await shot(page, name);
  await page.keyboard.up("Tab");
  await sleep(300);
}

/**
 * The stage's clear launch, with four pictures at each goal in turn as Boop comes to it (a break
 * or the bell): NAME_hit_0..3 at the first goal, NAME_hit2_0..3 at the second, and so on. Then
 * NAME_after with the debris at rest. The report has the view's frame at each picture.
 */
async function hit(page, level, name, report) {
  const [, pull0, angle] = CLEAR[level];
  // The clear launches are tuned for the default material. Dough is lighter: stages 3 and 6 need
  // more pull for each goal to go
  const pull = MATERIAL === 3 ? [pull0, pull0, 0.95, pull0, pull0, 1.0][level] : pull0;
  const goals = await page.evaluate(() => (window.__squishyLook ? window.__squishyLook.stats().goals || [] : []).map((g) => g.x).sort((a, b) => a - b));
  const xs = goals.length ? goals : [null];
  report.hits = report.hits || {};
  report.hits[name] = { goals: xs, frames: [], lights: [] };
  let b0 = (await R(page)).breaks;
  await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, angle]);
  for (let g = 0; g < xs.length; g++) {
    // A break of this goal, or Boop at its place (the bell does not break)
    await page
      .waitForFunction(([n, x]) => { const s = window.__squishyRange.getState(); return s.breaks > n || (x != null && s.com[0] > x - 0.3) || s.phase === "tally"; }, [b0, xs[g]], { timeout: 12000, polling: "raf" })
      .catch(() => {});
    for (let k = 0; k < 4; k++) {
      await shot(page, `${name}_hit${g ? g + 1 : ""}_${k}`);
      const st = await R(page);
      report.hits[name].frames.push([g, k, st.frame.cx, st.frame.cy, st.frame.w, st.breaks, st.phase]);
    }
    report.hits[name].lights.push(await page.evaluate(() => (window.__squishyLook ? window.__squishyLook.stats().lightNames : null)));
    b0 = (await R(page)).breaks;
  }
  await waitFor(page, "() => window.__squishyRange.getState().phase === 'tally'", 20000).catch(() => {});
  await sleep(600);
  await shot(page, `${name}_after`);
  report.hits[name].card = (await R(page)).card;
  await page.click("#btn-range-again").catch(() => {});
  await sleep(600);
}

/**
 * A held pull by a real mouse drag, against the stage's clear angle: one picture at ``fracs[i]`` of
 * a full pull each (the aim arrow shows). The drag ends with Escape: no launch.
 */
async function pulls(page, level, name, report) {
  const [, , angle] = CLEAR[level];
  const pts = await page.evaluate(() => window.__squishyRange.screenPoints());
  const a = (angle * Math.PI) / 180;
  const dx = -Math.cos(a) * pts.dragPx;
  const dy = Math.sin(a) * pts.dragPx;
  const bx = pts.boop.x;
  const by = pts.boop.y;
  await page.mouse.move(bx, by);
  await page.mouse.down();
  let at = 0;
  for (const [label, frac] of [["mid", 0.5], ["full", 1.0]]) {
    await page.mouse.move(bx + dx * frac, by + dy * frac, { steps: 10 });
    at = frac;
    await sleep(500);
    await shotAt(page, `${name}_pull_${label}`, report);
    const st = await R(page);
    report.pulls = report.pulls || {};
    report.pulls[`${name}_${label}`] = { aim: st.aim, arrow: Boolean(st.aimArrow), seat: st.seat.mode };
  }
  await page.keyboard.press("Escape");
  await page.mouse.up();
  await sleep(300);
  return at;
}

/** Hold a pan key until the view stops (the stage's end or its top). */
async function panTo(page, code) {
  await page.keyboard.down(code);
  let last = null;
  for (let i = 0; i < 60; i++) {
    await sleep(150);
    const f = (await R(page)).frame;
    const now = `${f.cx.toFixed(3)} ${f.cy.toFixed(3)}`;
    if (now === last) break;
    last = now;
  }
  await page.keyboard.up(code);
  await sleep(350);
}

/**
 * The planning view of a stage: zoomed out to the stage's limit, then at the play view's zoom at
 * the stage's far end, at its top there, and at the top over the launcher.
 */
async function plan(page, name, report) {
  await page.mouse.move(W * 0.5, H * 0.3);
  for (let i = 0; i < 14; i++) {
    await page.mouse.wheel(0, 100);
    await sleep(50);
  }
  await sleep(900);
  await shot(page, `${name}_plan_out`);
  const st = await R(page);
  report.plan = report.plan || {};
  report.plan[name] = { out: st.frame, launcher: st.frames && st.frames.launcher, overview: st.frames && st.frames.overview };
  await page.keyboard.press("Space");
  await sleep(900);
  await panTo(page, "KeyD");
  await shot(page, `${name}_pan_end`);
  report.plan[name].end = (await R(page)).frame;
  await panTo(page, "KeyW");
  await shot(page, `${name}_pan_end_top`);
  await panTo(page, "KeyA");
  await shot(page, `${name}_pan_start_top`);
  await page.keyboard.press("Space");
  await sleep(900);
}

async function shots(port, report) {
  const browser = await launchBrowser(false);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    await sleep(1200);
    // A material other than the default one, chosen in the play room
    await send(page, { cmd: "set_preset", preset: MATERIAL });
    await sleep(900);
    await shot(page, "room");
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(400);
    const hasLook = await page.evaluate(() => Boolean(window.__squishyLook));
    report.look = hasLook ? await page.evaluate(() => window.__squishyLook.stats()) : null;

    // Stage 1: at rest, two pulls with the arrow, the whole rig, the planning view, a hit
    await stage(page, 0);
    if (hasLook) {
      // Auto: the level that the start's measure took. Then the Settings group, and Medium for
      // the pictures (the same level on each machine)
      await waitFor(page, "() => window.__squishyLook.stats().startMs != null", 8000).catch(() => {});
      report.auto = await page.evaluate(() => window.__squishyLook.stats());
      await page.click("#btn-settings");
      await sleep(500);
      await page.evaluate(() => document.getElementById("set-look-group")?.scrollIntoView({ block: "center" }));
      await sleep(300);
      await shot(page, "settings");
      const pick = async (id) => {
        await page.click(`#set-look-${id}`);
        await sleep(600);
        const st = await page.evaluate(() => window.__squishyLook.stats());
        return { quality: st.quality, choice: st.choice, fixed: st.fixed, kept: await page.evaluate(() => localStorage.getItem("squishy.range.look")), label: await page.evaluate(() => document.getElementById("set-look-val")?.textContent) };
      };
      report.settings = { low: await pick("low"), high: await pick("high"), auto: await pick("auto"), medium: await pick("medium") };
      await page.click("#btn-settings-close").catch(() => {});
      await sleep(600);
    }
    await shotAt(page, "s1_launcher", report);
    await pulls(page, 0, "s1", report);
    await wide(page, "s1_wide");
    if (!QUICK) await plan(page, "s1", report);
    await hit(page, 0, "s1", report);

    // Stage 2
    await stage(page, 1);
    await shotAt(page, "s2_launcher", report);
    await pulls(page, 1, "s2", report);
    await wide(page, "s2_wide");
    if (!QUICK) await plan(page, "s2", report);
    await hit(page, 1, "s2", report);

    // The other stages: the launcher, the cannon's pull on stage 3, the whole rig, the planning
    // view, and the clear launch with its hits
    for (const level of [2, 3, 4, 5]) {
      await stage(page, level);
      await shotAt(page, `s${level + 1}_launcher`, report);
      if (level === 2) await pulls(page, level, "s3", report);
      await wide(page, `s${level + 1}_wide`);
      if (!QUICK) await plan(page, `s${level + 1}`, report);
      await hit(page, level, `s${level + 1}`, report);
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
      await send(page, { cmd: "set_preset", preset: MATERIAL });
      await sleep(400);
      for (const q of QUICK ? [] : ["low", "medium", "high"]) {
        await page.evaluate((x) => window.__squishyLook.setQuality(x), q);
        await sleep(900);
        await shot(page, `q_${q}`);
        await wide(page, `q_${q}_wide`);
      }
      // A stage change on Low (its far plates are painted again)
      await page.evaluate(() => window.__squishyLook.setQuality("low"));
      await stage(page, 3);
      await shot(page, "q_low_s4");
      await page.evaluate(() => window.__squishyLook.setQuality("medium"));
      await stage(page, 0);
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
  const levels = String(arg("--levels", "low,medium")).split(",");
  const browser = await launchBrowser(true);
  try {
    const { page, errors, renderer } = await openPage(browser, port, SOFT ? levels[0] : "");
    report.renderer = renderer;
    report.soft = SOFT;
    await sleep(1000);
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(600);
    report.start = await page.evaluate(() => window.__squishyLook.stats());
    const out = {};
    for (const q of levels) {
      if (q !== report.start.quality || levels.length > 1) await page.evaluate((x) => window.__squishyLook.setQuality(x), q);
      await stage(page, 0);
      await sleep(800);
      const row = { all: stats(await frames(page, "false", SECONDS * 1000)) };
      for (const name of ["sky", "clouds", "far", "flats", "grass", "world", "shadow", "rig", "boop", "post"]) {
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

/** A CPU renderer: the frame times of each look in --looks, each on a page of its own. */
async function cpu(port, report) {
  const out = {};
  for (const look of String(arg("--looks", "off,soft")).split(",")) {
    const row = {};
    out[look] = row;
    const browser = await launchBrowser(!process.argv.includes("--paced"));
    try {
      const t0 = Date.now();
      const { page, errors, renderer } = await openPage(browser, port, look);
      report.renderer = renderer;
      row.errors = errors;
      await sleep(800);
      if (!(await R(page)).on) await page.click("#btn-range");
      await sleep(400);
      await stage(page, 0);
      row.ready_s = (Date.now() - t0) / 1000;
      row.draw = await page.evaluate(() => (window.__squishyLook ? window.__squishyLook.stats() : null));
      row.launcher = stats(await frames(page, "false", SECONDS * 1000));
      await shot(page, `cpu_${look}`);
      const [, pull, angle] = CLEAR[0];
      await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, angle]);
      await waitFor(page, "() => window.__squishyRange.getState().phase === 'flight'", 8000).catch(() => {});
      row.flight = stats(await frames(page, "window.__squishyRange.getState().phase !== 'flight'", 15000));
      await waitFor(page, "() => window.__squishyRange.getState().phase === 'tally'", 20000).catch(() => {});
      row.broke = (await R(page)).breaks;
      // A stage change (its far plates are painted again): the longest stop of the page
      await page.click("#btn-range-again").catch(() => {});
      await sleep(500);
      const t1 = Date.now();
      await stage(page, 3);
      row.stage4_s = (Date.now() - t1) / 1000;
      row.stage4 = stats(await frames(page, "false", SECONDS * 1000));
      await shot(page, `cpu_${look}_s4`);
      row.state = await page.evaluate(() => window.__squishy.connectionState);
    } catch (e) {
      row.failed = String(e).slice(0, 400);
    } finally {
      await browser.close();
    }
  }
  report.soft = SOFT;
  report.cpu = out;
}

async function main() {
  const { proc, port } = await startServer();
  const report = { tag: TAG, size: `${W}x${H}` };
  try {
    if (MODE === "smoke") await smoke(port, report);
    if (MODE === "parts") await parts(port, report);
    if (MODE === "cpu") await cpu(port, report);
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
