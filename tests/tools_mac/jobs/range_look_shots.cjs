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
 * The injury (--mode hurt): launches that hurt Boop, and hard hits that he survives. For each kind
 * of result (a knock-out of a part, a torn limb, a survived hit; at the launcher or in the flight)
 * the first launch that gives it is kept: KIND_f0..f5 (six frames from the hit to rest, JPEG at
 * quality 95 from the page's screencast, so that the frame of the hit is not missed), KIND_card
 * (the card, when it came) and KIND.mp4 or KIND.webm (a clip from just before the hit to rest).
 * The report has each launch with its result and the look's own count of what it drew, and the
 * frame times of the kept launches on each quality level (a page with no frame limit).
 * --only a,b limits the launches to those names. --look NAME asks for a level by the address.
 * The injury with the rest of the Range (--mode hurtcheck): a knock-out and a tear, each with the
 * beat, the late card (Again, Next, the Shop offer), the pan after rest, the Shop from the card, and
 * R from the card, in the flight and before the card. Pictures tog_NAME_*. Then ``marks``: what is
 * drawn near his head after a hard hit. Then ``cost``: the longest frames of a hurt launch, each
 * with the time of the look's and the view's methods in it.
 * The injury with the long flight (--mode flightcheck, Rubber as in the flight's own proof): on the
 * Open Field and on the Brick Viaduct a knock-out and a tear (pictures fly_COURSE_KIND_*), a clean
 * flight after them (600 m on the Field by the proof's hold policy, the clear on the Viaduct), the
 * frames over 40 ms of the long run with the distance of each, and the page errors.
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

/**
 * Wait until ``expr`` is true in the page. ``expr`` is a function, or the text of a function.
 * Playwright reads a text as an expression: the text of a function is a function, which is true
 * at once. Until round t3 each wait with a text was thus no wait. The text is called here.
 */
async function waitFor(page, expr, ms) {
  await page.waitForFunction(typeof expr === "string" ? `(${expr})()` : expr, null, { timeout: ms, polling: 30 });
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

async function openPage(browser, port, look = arg("--look", SOFT ? "low" : "")) {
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

const HOME_ANY = "() => { const s = window.__squishyRange.getState(); return s.phase === 'room' && s.intro === 'done' && !s.overview && s.seat.mode === 'seat'; }";

/** A long course ("viaduct" or "field": free kit, server/range_flight.py) with ``kit`` over its own kit. */
async function course(page, key, kit = {}, launcher = "cannon") {
  await send(page, { cmd: "range_level", course: key });
  await page.waitForFunction((k) => window.__squishyRange.getState().course === k, key, { timeout: 8000, polling: 50 }).catch(() => {});
  await send(page, { cmd: "range_level", launcher });
  for (let i = 0; i < 40; i++) {
    if (await page.evaluate(`(${HOME_ANY})()`)) break;
    await page.keyboard.press("Shift"); // a key skips the course's opening frame
    await sleep(300);
  }
  await waitFor(page, HOME_ANY, 15000);
  if (Object.keys(kit).length) await send(page, { cmd: "range_kit", ...kit });
  await sleep(800);
}

async function stage(page, level, kit = {}, launcher = typeof level === "string" ? "cannon" : CLEAR[level][0]) {
  if (typeof level === "string") return course(page, level, kit, launcher);
  await send(page, { cmd: "range_kit", sling: 0, cannon: 0, helmet: 0, kneepads: 0, chestpad: 0, ...KITS[level], ...kit, open: 6 });
  await sleep(250);
  await send(page, { cmd: "range_level", level, launcher });
  // The new stage must be there before the wait for its launcher view. Rounds 11 to 14 did not
  // wait for it: on stages 3 to 6 the "launcher" picture was the stage's opening overview.
  await page.waitForFunction((n) => Number(window.__squishyRange.getState().level) === n, level, { timeout: 8000, polling: 50 }).catch(() => {});
  // With main's pan and aim gauge the frame at the launcher has no fixed width: the earlier check of
  // the width was never true (round t4 showed it, with the first true waits). The opening frame
  // must be over, then the camera gets a moment to come to the launcher.
  for (let i = 0; i < 40; i++) {
    if (await page.evaluate(`(${HOME_ANY})()`)) break;
    await page.keyboard.press("Shift"); // a key skips the stage's opening frame
    await sleep(300);
  }
  await waitFor(page, HOME_ANY, 15000);
  await sleep(1300);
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

// ---- The injury ------------------------------------------------------------------------

// [name, stage (from 0), kit change, launcher, pull, angle (deg), "spread" to hold the limbs out]
// The six "hard" launches are those of server/range_levels.py. The others look for a hard landing
// (a break in the flight, with a contact) and for a hard hit that Boop survives.
const HURT_RUNS = [
  ["s1_hard", 0, {}, "sling", 1.0, 20, ""],
  ["s4_hard", 3, { chestpad: 0 }, "cannon", 0.9, 12, ""],
  ["s5_hard", 4, { kneepads: 0 }, "cannon", 1.0, -6, ""],
  ["s3_hard", 2, { cannon: 3 }, "cannon", 0.8, 10, ""],
  ["s4_clear", 3, {}, "cannon", 0.8, 12, ""],
  ["s2_hard", 1, {}, "sling", 1.0, 65, ""],
  ["s6_hard", 5, { chestpad: 1 }, "cannon", 0.95, 5, ""],
  ["s3_spread", 2, { kneepads: 0 }, "cannon", 0.8, 20, "spread"],
  ["s2_spread", 1, { kneepads: 0 }, "sling", 0.8, 65, "spread"],
  ["s3_low", 2, { kneepads: 0, helmet: 0 }, "cannon", 0.7, -10, ""],
  // The clear launches with one piece of gear left off: a hard landing breaks the bare part
  ["s3_bare_legs", 2, { kneepads: 0 }, "cannon", 0.8, 20, ""],
  ["s4_bare_legs", 3, { kneepads: 0 }, "cannon", 0.8, 12, ""],
  ["s5_bare_legs", 4, { kneepads: 0 }, "cannon", 0.8, -6, ""],
  ["s6_bare_legs", 5, { kneepads: 0 }, "cannon", 0.9, 5, ""],
  ["s2_bare_head", 1, { helmet: 0 }, "sling", 0.7, 65, ""],
  ["s4_bare_head", 3, { helmet: 0 }, "cannon", 0.8, 12, ""],
  ["s6_bare_head", 5, { helmet: 0 }, "cannon", 0.9, 5, ""],
  ["s4_bare_chest", 3, { chestpad: 0 }, "cannon", 0.8, 12, ""],
  ["s6_bare_chest", 5, { chestpad: 0 }, "cannon", 0.9, 5, ""],
  ["s1_p85", 0, {}, "sling", 0.85, 20, ""],
  ["s1_p85_low", 0, {}, "sling", 0.85, 0, ""],
  ["s5_clear", 4, {}, "cannon", 0.8, -6, ""],
  ["s1_clear", 0, {}, "sling", 0.7, 20, ""],
  ["s6_clear", 5, {}, "cannon", 0.9, 5, ""],
  ["s2_clear", 1, {}, "sling", 0.7, 65, ""],
  ["s3_clear", 2, {}, "cannon", 0.8, 20, ""],
];
const PART_NAMES = ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"];
const HURT_AT_MS = [0, 70, 220, 550, 1200];

/** An encoder for the clips: the computer's ffmpeg (MP4), or the one that Playwright brings (WebM). */
function findFfmpeg() {
  const out = [];
  for (const dir of (process.env.PATH || "").split(path.delimiter).concat(["/opt/homebrew/bin", "/usr/local/bin"])) {
    const p = path.join(dir, "ffmpeg");
    if (dir && fs.existsSync(p) && !out.some((o) => o.bin === p)) out.push({ bin: p, ext: "mp4" });
  }
  try {
    let d = chromium.executablePath();
    while (d && path.basename(d) !== "ms-playwright" && path.dirname(d) !== d) d = path.dirname(d);
    for (const n of fs.readdirSync(d)) {
      if (!n.startsWith("ffmpeg")) continue;
      for (const f of fs.readdirSync(path.join(d, n))) if (f.startsWith("ffmpeg")) out.push({ bin: path.join(d, n, f), ext: "webm" });
    }
  } catch {
    // none
  }
  return out;
}

/** Encode JPEG ``frames`` (30 for each second) to OUT/NAME.mp4 or .webm. Returns the file's name or "". */
async function clip(frames, name) {
  for (const { bin, ext } of findFfmpeg()) {
    const file = path.join(OUT_DIR, `${name}.${ext}`);
    const codec = ext === "mp4"
      ? ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "fast", "-vf", "scale=1280:-2"]
      : ["-c:v", "vp8", "-qmin", "0", "-qmax", "40", "-crf", "8", "-deadline", "realtime", "-speed", "6", "-b:v", "5M", "-threads", "2"];
    const ok = await new Promise((done) => {
      const p = spawn(bin, ["-loglevel", "error", "-f", "image2pipe", "-framerate", "30", "-c:v", "mjpeg", "-i", "pipe:0", "-y", "-an", "-r", "30", ...codec, file], { stdio: ["pipe", "ignore", "ignore"] });
      p.on("error", () => done(false));
      p.on("close", (code) => done(code === 0));
      p.stdin.on("error", () => {});
      for (const f of frames) p.stdin.write(f);
      p.stdin.end();
    });
    if (ok && fs.existsSync(file) && fs.statSync(file).size > 2000) return path.basename(file);
    try {
      fs.unlinkSync(file);
    } catch {
      // none
    }
  }
  return "";
}

/** One launch with the page's screencast. Returns {row (for the report), frames, watch}. */
async function hurtRun(page, cdp, run) {
  const [name, level, kit, launcher, pull, angle, hold] = run;
  await stage(page, level, kit, launcher);
  await page.evaluate(() => {
    const w = (window.__hurtWatch = { t: 0, kind: null, globT: 0, globs: 0, cardT: 0, launchT: Date.now(), stop: false, track: [] });
    const step = () => {
      if (w.stop || window.__hurtWatch !== w) return;
      const h = window.__squishyLook ? window.__squishyLook.stats().hurt : null;
      if (h) {
        const now = Date.now();
        const b = window.__squishyRange.screenPoints().boop;
        w.track.push([now, Math.round(b.x), Math.round(b.y)]);
        if (h.kind && !w.t) {
          w.t = now;
          w.kind = h.kind;
        }
        // A survived hit with a contact: the look's count of his hardest one goes up
        if (!w.t && h.near > w.globs + 1e-6) {
          w.globs = h.near;
          w.globT = now;
        }
        const card = document.querySelector(".rg-card");
        if (w.t && !w.cardT && card && !card.hidden && !card.classList.contains("rg-wait")) w.cardT = now;
      }
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
  const frames = [];
  const onFrame = (f) => {
    frames.push({ t: f.metadata.timestamp * 1000, data: Buffer.from(f.data, "base64") });
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  };
  cdp.on("Page.screencastFrame", onFrame);
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 95, everyNthFrame: 1 });
  await sleep(300);
  await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, angle]);
  if (hold) await send(page, { cmd: "range_hold", on: true });
  // To the end of the run; after an injury, until the card came (it waits for his rest)
  await page
    .waitForFunction(() => { const s = window.__squishyRange.getState(); const w = window.__hurtWatch; return s.phase === "tally" && (!w.t || w.cardT); }, null, { timeout: 18000, polling: 100 })
    .catch(() => {});
  await sleep(1100);
  await cdp.send("Page.stopScreencast").catch(() => {});
  cdp.off("Page.screencastFrame", onFrame);
  const watch = await page.evaluate(() => { const w = window.__hurtWatch; w.stop = true; return { ...w }; });
  const st = await R(page);
  const look = await page.evaluate(() => (window.__squishyLook ? window.__squishyLook.stats().hurt : null));
  const last = st.lastRun || {};
  const row = {
    name, stage: level + 1, kit, launcher, pull, angle, hold,
    result: last.result, part: last.part, why: last.why, gave: last.gave, card: st.card, look,
    hitMs: watch.t ? watch.t - watch.launchT : null, cardAfterMs: watch.t && watch.cardT ? watch.cardT - watch.t : null, frames: frames.length,
  };
  if (hold) await send(page, { cmd: "range_hold", on: false });
  await page.keyboard.press("KeyR"); // Again is one key away
  await sleep(700);
  return { row, frames, watch };
}

/** The kind of a launch's result: "ko_torso_launch", "pop_leg_l_flight", "near" or "". */
function hurtKind(row) {
  const g = row.look && row.look.gave && row.look.gave[0];
  if (g) return `${g[1]}_${PART_NAMES[g[0]] || g[0]}_${String(row.why || "").endsWith("_launch") ? "launch" : "flight"}`;
  return row.look && row.look.near > 0 ? "near" : "";
}

async function hurt(port, report) {
  const only = arg("--only", "") ? arg("--only", "").split(",") : null;
  const runs = HURT_RUNS.filter((r) => !only || only.includes(r[0]));
  const kept = {};
  let browser = await launchBrowser(false);
  try {
    const { ctx, page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    report.soft = SOFT;
    await sleep(1200);
    await shot(page, "hurt_room"); // the entry is the play room
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(900);
    report.look = await page.evaluate(() => (window.__squishyLook ? { quality: window.__squishyLook.stats().quality } : null));
    const cdp = await ctx.newCDPSession(page);
    report.runs = [];
    for (const run of runs) {
      let got = null;
      try {
        got = await hurtRun(page, cdp, run);
      } catch (e) {
        report.runs.push({ name: run[0], failed: String(e).slice(0, 300) });
        continue;
      }
      const { row, frames, watch } = got;
      const kind = hurtKind(row);
      row.kind = kind;
      report.runs.push(row);
      const t0 = watch.t || watch.globT;
      if (!kind || kept[kind] || !t0 || !frames.length) continue;
      kept[kind] = run;
      const at = (t) => frames.find((f) => f.t >= t) || frames[frames.length - 1];
      const times = HURT_AT_MS.map((ms) => t0 + ms);
      // The sixth frame: at rest. After an injury, just before the card; else two seconds on
      times.push(watch.cardT ? watch.cardT - 60 : watch.t ? frames[frames.length - 1].t : t0 + 2200);
      times.forEach((t, k) => fs.writeFileSync(path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}${kind}_f${k}.jpg`), at(t).data));
      // Where Boop is in each of the six pictures (page pixels), for a close crop
      row.boopAt = times.map((t) => { const f = at(t); const m = watch.track.find((x) => x[0] >= f.t - 8) || watch.track[watch.track.length - 1]; return m ? [m[1], m[2]] : null; });
      if (watch.cardT) fs.writeFileSync(path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}${kind}_card.jpg`), frames[frames.length - 1].data);
      // The clip: from just before the hit to the end, 30 pictures for each second of the run
      const seq = [];
      const end = Math.min(frames[frames.length - 1].t, t0 + 7000);
      let k = 0;
      for (let t = t0 - 700; t <= end; t += 1000 / 30) {
        while (k + 1 < frames.length && frames[k + 1].t <= t) k++;
        seq.push(frames[k].data);
      }
      row.clip = await clip(seq, `${TAG ? TAG + "_" : ""}${kind}`);
      row.kept = true;
    }
    report.kept = Object.fromEntries(Object.entries(kept).map(([k, r]) => [k, r[0]]));
    report.errors = errors;
  } finally {
    await browser.close();
  }
  // The frame times of the kept launches on each level: a page with no frame limit
  if (process.argv.includes("--no-times") || !Object.keys(kept).length) return;
  browser = await launchBrowser(true);
  try {
    const { page, errors } = await openPage(browser, port);
    await sleep(1000);
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(600);
    const out = {};
    const levels = arg("--look", "") ? [arg("--look", "")] : ["low", "medium", "high"];
    for (const q of levels) {
      if (!arg("--look", "")) await page.evaluate((x) => window.__squishyLook.setQuality(x), q);
      out[q] = {};
      // One launch of each sort is enough for the cost: a knock-out, a torn limb, a survived hit
      const sorts = ["ko", "pop", "near"].map((s) => Object.entries(kept).find(([k]) => k.startsWith(s))).filter(Boolean);
      for (const [kind, run] of sorts) {
        const [, level, kit, launcher, pull, angle, hold] = run;
        await stage(page, level, kit, launcher);
        await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, angle]);
        if (hold) await send(page, { cmd: "range_hold", on: true });
        const dts = await frames(page, "window.__squishyRange.getState().phase === 'tally'", 15000);
        out[q][kind] = { ...stats(dts), look: await page.evaluate(() => { const h = window.__squishyLook.stats().hurt; return { kind: h.kind, gave: h.gave, globs: h.globs, limbs: h.limbs.length }; }) };
        if (hold) await send(page, { cmd: "range_hold", on: false });
        await page.keyboard.press("KeyR");
        await sleep(600);
      }
    }
    report.hurtTimes = out;
    report.errors_times = errors;
  } finally {
    await browser.close();
  }
}

const CARD_SEEN = "() => { const c = document.querySelector('#range-card'); return Boolean(c && !c.hidden && !c.classList.contains('rg-wait')); }";
const CARD_SEEN_NOW = `(${CARD_SEEN})()`; // a string for waitForFunction is an expression: this one is the call
const hurtNow = (page) =>
  page.evaluate(() => { const h = window.__squishyLook.stats().hurt; return { kind: h.kind, gave: h.gave, globs: h.globs, smears: h.smears, pool: h.pool, limbs: h.limbs.length, waiting: h.waiting, face: h.face }; });
const launchRun = (page, run) => page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [run[4], run[5]]);
const waitHurt = (page) => page.waitForFunction(() => window.__squishyLook.stats().hurt.kind, null, { timeout: 9000, polling: "raf" });

/** What is drawn near Boop's head now: each visible sprite, point set and instance set, and each mesh there. */
const NEAR_HEAD = () => {
  const L = window.__squishyLook.debug();
  const c = L.view._centW;
  const near = (x, y) => Math.hypot(x - c[0], y - c[1]) < 0.45;
  const out = [];
  L.studio.scene.traverse((o) => {
    if (!(o.isMesh || o.isPoints || o.isSprite || o.isLine)) return;
    for (let p = o; p; p = p.parent) if (!p.visible) return;
    const m = Array.isArray(o.material) ? o.material[0] : o.material;
    const row = { name: o.name || "", type: o.type, parent: (o.parent && o.parent.name) || "", col: m && m.color ? m.color.getHexString() : "", ro: o.renderOrder };
    const e = o.matrixWorld.elements;
    if (o.isInstancedMesh) {
      const a = o.instanceMatrix.array;
      let n = 0;
      for (let i = 0; i < o.count; i++) {
        const sx = Math.hypot(a[16 * i], a[16 * i + 1], a[16 * i + 2]);
        if (sx > 1e-4 && near(a[16 * i + 12] + e[12], a[16 * i + 13] + e[13])) n++;
      }
      if (n) out.push({ ...row, count: o.count, nearHead: n });
    } else if (o.isPoints) {
      const a = o.geometry.attributes.position.array;
      let n = 0;
      for (let i = 0; i + 2 < a.length; i += 3) if (near(a[i] + e[12], a[i + 1] + e[13])) n++;
      if (n) out.push({ ...row, nearHead: n });
    } else if (near(e[12], e[13]) && (o.isSprite || o.isLine || (m && (m.transparent || m.emissive)))) {
      out.push({ ...row, at: [+(e[12] - c[0]).toFixed(2), +(e[13] - c[1]).toFixed(2)], scale: +Math.hypot(e[0], e[1], e[2]).toFixed(3), op: m ? m.opacity : null });
    }
  });
  return out.slice(0, 60);
};

/** Time each method of the look and the view, for each frame (the cost check). */
const COST_INSTALL = () => {
  const L = window.__squishyLook.debug();
  const acc = {};
  const P = (window.__cost = { frames: [], stop: false });
  const wrap = (obj, label) => {
    if (!obj || obj.__costWrapped) return;
    obj.__costWrapped = true;
    const proto = Object.getPrototypeOf(obj);
    for (const k of Object.getOwnPropertyNames(proto)) {
      const d = Object.getOwnPropertyDescriptor(proto, k);
      if (k === "constructor" || !d || typeof d.value !== "function") continue;
      const f = obj[k];
      obj[k] = function (...a) {
        const t = performance.now();
        try {
          return f.apply(this, a);
        } finally {
          acc[`${label}.${k}`] = (acc[`${label}.${k}`] || 0) + performance.now() - t;
        }
      };
    }
  };
  for (const [k, o] of Object.entries({ look: L, hurt: L.hurt, view: L.view, post: L.post, rigs: L.rigs, world: L.world, far: L.far, boop: L.boop, fx: L.fx, lighting: L.lighting, shade: L.shade, studio: L.studio, vfx: L.studio.vfx })) wrap(o, k);
  const info = L.studio.renderer.info;
  let last = performance.now();
  let progs = info.programs ? info.programs.length : 0;
  const step = (now) => {
    const np = info.programs ? info.programs.length : 0;
    const top = Object.entries(acc).filter(([, v]) => v > 2).sort((a, b) => b[1] - a[1]).slice(0, 12).map(([k, v]) => [k, +v.toFixed(1)]);
    P.frames.push({ t: +now.toFixed(0), dt: +(now - last).toFixed(1), newPrograms: np - progs, beats: L.hurt.beats, hold: L.post.holding ? 1 : 0, globs: L.hurt.globMesh.count, phase: window.__squishyRange.getState().phase, top });
    last = now;
    progs = np;
    for (const k of Object.keys(acc)) delete acc[k];
    if (P.frames.length > 20000) P.frames.shift();
    if (!P.stop) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
};

const FULL_KIT = { helmet: 2, kneepads: 2, chestpad: 2, glide: 2, cannon: 3, sling: 3 };

/** Frame intervals of the page from now on: all of them, and each one over 40 ms with the distance. */
const FRAMES_INSTALL = () => {
  const F = (window.__fl = { dts: [], long: [], stop: false });
  let last = performance.now();
  const step = (now) => {
    const dt = now - last;
    last = now;
    F.dts.push(dt);
    if (dt > 40) F.long.push([Math.round(window.__squishyRange.getState().distM), Math.round(dt)]);
    if (!F.stop) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
};
const FRAMES_READ = () => {
  const F = window.__fl;
  F.stop = true;
  const s = F.dts.slice(2).sort((a, b) => a - b);
  const q = (p) => (s.length ? +s[Math.min(s.length - 1, Math.floor((s.length - 1) * p))].toFixed(1) : 0);
  return { n: s.length, p50: q(0.5), p95: q(0.95), p99: q(0.99), max: q(1), over40: F.long.length, long: F.long.slice(0, 40) };
};

/** One hurt launch on a course: the beat, the flight after it, the card. */
async function flyHurt(page, key, name, kit, pull, angle, row) {
  await course(page, key, { ...FULL_KIT, ...kit });
  await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, angle]);
  const got = await waitHurt(page).then(() => true, () => false);
  row.kit = kit;
  row.launch = [pull, angle];
  if (!got) {
    const st = await R(page);
    row.noBreak = { phase: st.phase, distM: Math.round(st.distM), result: st.lastRun && st.lastRun.result };
    await waitFor(page, "() => window.__squishyRange.getState().phase === 'tally'", 30000).catch(() => {});
    await page.keyboard.press("KeyR");
    await sleep(900);
    return false;
  }
  const tb = Date.now();
  await sleep(50);
  await shot(page, `fly_${key}_${name}_1_beat`);
  row.atBeat = { hurt: await hurtNow(page), distM: Math.round((await R(page)).distM), cardSeen: await page.evaluate(`(${CARD_SEEN})()`) };
  await sleep(700);
  await shot(page, `fly_${key}_${name}_2_flight`);
  await sleep(900);
  await shot(page, `fly_${key}_${name}_3_later`);
  await page.waitForFunction(CARD_SEEN_NOW, null, { timeout: 30000, polling: 50 }).catch(() => {});
  row.cardAfterMs = Date.now() - tb;
  // Did he rest when the card came?
  const a = await R(page);
  const ta = Date.now();
  await sleep(250);
  const b = await R(page);
  row.atCard = { phase: b.phase, distM: Math.round(b.distM), speedMps: +((Math.hypot(b.com[0] - a.com[0], b.com[1] - a.com[1]) * 1000) / Math.max(1, Date.now() - ta)).toFixed(2), card: b.card, result: b.lastRun && b.lastRun.result, part: b.lastRun && b.lastRun.part, why: b.lastRun && b.lastRun.why, hurt: await hurtNow(page) };
  await sleep(800);
  await shot(page, `fly_${key}_${name}_4_card`);
  await page.keyboard.press("KeyR");
  await sleep(1100);
  const c = await R(page);
  row.afterR = { phase: c.phase, card: c.card, hurt: await hurtNow(page) };
  return true;
}

/** A clean flight with the hold policy of the flight's proof (tests/e2e/range_fly_proof_mac.cjs). */
async function flyClean(page, key, row, tag) {
  await course(page, key, FULL_KIT);
  await page.evaluate(FRAMES_INSTALL);
  const programs = () => page.evaluate(() => window.__squishyLook.debug().studio.renderer.info.programs.length);
  row.programsBefore = await programs();
  setTimeout(() => programs().then((n) => (row.programsAt2s = n)).catch(() => {}), 2000);
  const [pull, ang] = key === "field" ? [0.82, 26.0] : [0.8, 24.0];
  await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, ang]);
  await waitFor(page, "() => window.__squishyRange.getState().phase === 'flight'", 6000).catch(() => {});
  let holding = false;
  let prevD = 0;
  let prevY = 5;
  let prevT = Date.now();
  let vx = 20;
  let vy = 10;
  let maxD = 0;
  let maxY = 0;
  let beats = 0;
  const marks = key === "field" ? [100, 300, 520] : [60, 100];
  const t0 = Date.now();
  while (Date.now() - t0 < 95000) {
    const st = await R(page);
    if (st.phase !== "flight") break;
    const now = Date.now();
    const dt = (now - prevT) / 1000;
    const d = Number(st.distM) || 0;
    const y = Number(st.com && st.com[1]) || 0;
    if (dt >= 0.012 && dt <= 0.18) {
      vx = 0.65 * vx + 0.35 * ((d - prevD) / dt);
      vy = 0.65 * vy + 0.35 * ((y - prevY) / dt);
    }
    prevD = d;
    prevY = y;
    prevT = now;
    maxD = Math.max(maxD, d);
    maxY = Math.max(maxY, y);
    let want = false;
    if (key === "viaduct") {
      want = (d >= 34 && d < 82 && !(st.breaks > 0)) || st.breaks > 0;
    } else if (d >= 12 && y >= 0.75) {
      if (d < 30) want = d >= 22;
      else {
        const sec = Math.max(0, Math.floor((d - 40) / 80));
        const loc = d - (40 + sec * 80);
        const odd = sec % 2 === 1;
        const targets = odd ? [26.5, 49.0, 66.0] : [25.0, 48.5, 65.0];
        if ((Math.abs(loc - (odd ? 2 : 0)) <= 10 || loc >= 66) && y < 23) want = true;
        else if (y > 14 && vx < 16 && vy < 2) want = false;
        else {
          const diving = targets.some((tx) => tx - loc >= -1.5 && tx - loc <= 4.5 && y < 6.5 && vy < 1.5);
          want = !diving && !(vy > 3.5);
        }
      }
    }
    if (want !== holding) {
      if (want) await page.keyboard.down("Space");
      else await page.keyboard.up("Space");
      holding = want;
    }
    if (marks.length && d >= marks[0]) {
      const m = marks.shift();
      await shot(page, `fly_${key}_${tag}_${m}m`);
      beats = Math.max(beats, (await page.evaluate(() => window.__squishyLook.stats().hurt.beats)) || 0);
    }
    if (key === "field" && d >= 640) break;
    await sleep(18);
  }
  if (holding) await page.keyboard.up("Space");
  const end = await R(page);
  row.frames = await page.evaluate(FRAMES_READ);
  row.maxDistM = Math.round(maxD);
  row.maxHeightM = +maxY.toFixed(1);
  row.breaks = end.breaks;
  row.hurtInFlight = await hurtNow(page);
  row.beats = Math.max(beats, (await page.evaluate(() => window.__squishyLook.stats().hurt.beats)) || 0);
  await waitFor(page, "() => window.__squishyRange.getState().phase === 'tally'", 30000).catch(() => {});
  await sleep(1200);
  const fin = await R(page);
  row.result = fin.lastRun && fin.lastRun.result;
  row.measures = fin.lastRun && fin.lastRun.measures;
  row.card = fin.card;
  row.cardSeen = await page.evaluate(`(${CARD_SEEN})()`);
  await shot(page, `fly_${key}_${tag}_end`);
  await page.keyboard.press("KeyR");
  await sleep(1100);
}

async function flightcheck(port, report) {
  const browser = await launchBrowser(false);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    await sleep(1200);
    await send(page, { cmd: "set_preset", preset: 2 }); // Rubber, as in the flight's proof
    await sleep(900);
    await shot(page, "fly_room");
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(900);
    const out = (report.flight = {});
    const step = async (name, fn) => {
      const row = (out[name] = {});
      try {
        await fn(row);
      } catch (e) {
        row.failed = String(e).slice(0, 300);
        await page.keyboard.up("Space").catch(() => {});
        await page.keyboard.press("KeyR").catch(() => {});
        await sleep(1000);
      }
      row.errorsSoFar = errors.length;
    };
    for (const key of ["field", "viaduct"]) {
      // A knock-out and a tear: by the cannon's push with a pad left off. If the full kit is too
      // strong for that, a dive into the ground with no pads
      await step(`${key}_ko`, async (row) => {
        if (!(await flyHurt(page, key, "ko", { chestpad: 0 }, 1.0, 24, row))) {
          row.second = {};
          await flyHurt(page, key, "ko", { chestpad: 0, helmet: 0, kneepads: 0 }, 1.0, -28, row.second);
        }
      });
      await step(`${key}_clean_after_ko`, (row) => flyClean(page, key, row, "clean"));
      await step(`${key}_tear`, async (row) => {
        if (!(await flyHurt(page, key, "tear", { kneepads: 0 }, 1.0, 24, row))) {
          row.second = {};
          await flyHurt(page, key, "tear", { kneepads: 0, chestpad: 0 }, 1.0, 5, row.second);
        }
      });
      // A break in the flight, with a contact: a steep dive with no pads
      await step(`${key}_dive`, (row) => flyHurt(page, key, "dive", { helmet: 0, chestpad: 0, kneepads: 0 }, 0.8, -30, row));
      await step(`${key}_clean_after_tear`, (row) => flyClean(page, key, row, "clean2"));
    }
    report.look = await page.evaluate(() => { const s = window.__squishyLook.stats(); return { quality: s.quality, calls: s.calls, triangles: s.triangles }; });
    report.errors = errors;
  } finally {
    await browser.close();
  }
}

// The four launches of the sim half of the injury, as its own picture tool sets them
// (tests/e2e/range_hurt_shots.py): [name, stage, kit, launcher, pull, angle, hold]
const LIMB_RUNS = [
  ["leg_tear", 3, { helmet: 1, kneepads: 0, sling: 1, cannon: 2, chestpad: 1, glide: 0 }, "cannon", 0.8, 12.0, false],
  ["arm_tear", 3, { helmet: 2, kneepads: 2, sling: 1, cannon: 3, chestpad: 2, glide: 0 }, "cannon", 0.85, 12.0, true],
  ["ko_limp", 0, { helmet: 0, kneepads: 0, sling: 0, cannon: 0, chestpad: 0, glide: 0 }, "sling", 1.0, 20.0, false],
  ["leg_break", 2, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 2, glide: 0 }, "cannon", 0.62, -5.0, true],
  // The Mac's run of that launch broke nothing (rounds h1, h2): more bare-leg landings
  ["leg_break_b", 2, { helmet: 1, kneepads: 0, sling: 1, cannon: 1, chestpad: 0, glide: 0 }, "cannon", 0.8, 20.0, false],
  ["leg_break_c", 4, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 1, glide: 0 }, "cannon", 1.0, -6.0, false],
  ["leg_break_d", 2, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 2, glide: 0 }, "cannon", 0.8, -5.0, true],
  // Round h3 got no leg that broke alone: launches between "Short" (0.62) and a tear at the launcher (0.8)
  ["legv_b", 2, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 2, glide: 0 }, "cannon", 0.62, -5.0, false],
  ["legv_c", 2, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 2, glide: 0 }, "cannon", 0.7, -5.0, true],
  ["legv_d", 2, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 2, glide: 0 }, "cannon", 0.7, -5.0, false],
  ["legv_e", 2, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 2, glide: 0 }, "cannon", 0.75, -8.0, false],
  ["legv_f", 2, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 2, glide: 0 }, "cannon", 0.66, -14.0, false],
  ["legv_g", 2, { helmet: 2, kneepads: 0, sling: 1, cannon: 2, chestpad: 2, glide: 0 }, "cannon", 0.7, 30.0, false],
  // The leg tear's launch with kneepads: the same push with no tear
  ["clean_cannon", 3, { helmet: 1, kneepads: 2, sling: 1, cannon: 2, chestpad: 1, glide: 0 }, "cannon", 0.8, 12.0, false],
];
const HURT_ALL = () => {
  const h = window.__squishyLook.stats().hurt;
  const L = window.__squishyLook.debug().hurt;
  // Each limb mesh that is drawn, and the hidden share of each part on Boop's own skin
  const drawn = L.limbs.map((l) => ({ part: l.part, sim: Boolean(l.sim), visible: l.mesh.visible, cap: Boolean(l.cap && l.cap.visible) }));
  return { kind: h.kind, gave: h.gave, globs: h.globs, smears: h.smears, pool: h.pool, limbs: h.limbs, simLimbs: h.simLimbs, stumps: h.stumps, strands: h.strands, face: h.face, waiting: h.waiting, heldAt: h.heldAt, free: h.free, drawn, pending: L._pendingTears ? [...L._pendingTears.keys()] : null };
};

/**
 * One hurt launch in the game's frame at 10 m, or with the close camera: frames of the page's
 * screencast from the break on (a screenshot takes 0.3 s: too slow for the tear), then the card.
 */
async function limbRun(page, cdp, run, view, row) {
  const [name, level, kit, launcher, pull, ang, hold] = run;
  await send(page, { cmd: "set_preset", preset: 1 });
  await stage(page, level, kit, launcher);
  await page.mouse.move(W / 2, H / 2);
  for (let i = 0; i < 14 && (await R(page)).frame.w > 10.3; i++) {
    await page.mouse.wheel(0, -140);
    await sleep(60);
  }
  await sleep(550);
  if (view === "close") await page.evaluate(() => window.__squishyLook.closeup(true));
  await page.evaluate(() => {
    const w = (window.__limbWatch = { t: 0, launchT: 0, stop: false, rows: [] });
    const step = () => {
      if (w.stop || window.__limbWatch !== w) return;
      const h = window.__squishyLook.stats().hurt;
      const now = Date.now();
      if (h.kind && !w.t) w.t = now;
      if (w.t && now - w.t < 1600) w.rows.push([now - w.t, h.simLimbs, h.stumps, h.strands, h.globs, ...window.__squishyLook.debug().hurt.limbs.map((l) => Math.round(1000 * (l.radSim || 0)))]);
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
  const frames = [];
  const onFrame = (f) => {
    frames.push({ t: f.metadata.timestamp * 1000, data: Buffer.from(f.data, "base64") });
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  };
  cdp.on("Page.screencastFrame", onFrame);
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, everyNthFrame: 1 });
  await sleep(300);
  await page.evaluate(([p, a]) => { window.__limbWatch.launchT = Date.now(); window.__squishyRange.launch(p, a); }, [pull, ang]);
  if (hold) await send(page, { cmd: "range_hold", on: true });
  await page.waitForFunction(() => window.__limbWatch.t && Date.now() - window.__limbWatch.t > 1700, null, { timeout: name.startsWith("clean") ? 3500 : 14000, polling: 50 }).catch(() => {});
  await cdp.send("Page.stopScreencast").catch(() => {});
  cdp.off("Page.screencastFrame", onFrame);
  const watch = await page.evaluate(() => { const w = window.__limbWatch; w.stop = true; return { t: w.t, launchT: w.launchT, rows: w.rows }; });
  row.broke = Boolean(watch.t);
  row.frames = frames.length;
  row.breakAfterLaunchMs = watch.t ? watch.t - watch.launchT : null;
  if (!watch.t && frames.length && name.startsWith("clean")) {
    // No break: the same launch for a comparison, by the time after the launch
    row.shots = [];
    for (let i = 0; i < 14; i++) {
      const at = watch.launchT + 60 + 70 * i;
      let best = frames[0];
      for (const f of frames) if (Math.abs(f.t - at) < Math.abs(best.t - at)) best = f;
      fs.writeFileSync(path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}limb_${name}_${view}_${i}.jpg`), best.data);
      row.shots.push(Math.round(best.t - watch.launchT));
    }
  }
  if (watch.t && frames.length) {
    // The first frame with the sim's limb and its stump, and the counts along the tear
    const first = watch.rows.find((r) => r[1] > 0);
    row.simLimbAfterMs = first ? first[0] : null;
    row.track = watch.rows.filter((_, i) => i % 6 === 0).slice(0, 16);
    const marks = [0, 50, 100, 160, 240, 340, 480, 650, 900, 1300];
    row.shots = [];
    for (let i = 0; i < marks.length; i++) {
      let best = frames[0];
      for (const f of frames) if (Math.abs(f.t - (watch.t + marks[i])) < Math.abs(best.t - (watch.t + marks[i]))) best = f;
      fs.writeFileSync(path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}limb_${name}_${view}_${i}.jpg`), best.data);
      row.shots.push(Math.round(best.t - watch.t));
    }
  }
  await page.waitForFunction(CARD_SEEN_NOW, null, { timeout: 12000, polling: 100 }).catch(() => {});
  await sleep(300);
  await shot(page, `limb_${name}_${view}_card`);
  row.end = await page.evaluate(HURT_ALL);
  const fin = await R(page);
  row.result = fin.lastRun && fin.lastRun.result;
  row.why = fin.lastRun && fin.lastRun.why;
  row.card = fin.card;
  if (view === "game" && row.broke && name.startsWith("legv")) {
    // A launch of the search that broke him: a close picture of how he lies
    await page.evaluate(() => window.__squishyLook.closeup(true));
    await sleep(250);
    await shot(page, `limb_${name}_lies`);
    await page.evaluate(() => window.__squishyLook.closeup(false));
  }
  if (view === "close") {
    // Each limb that left him, where it lies
    for (const l of row.end.limbs || []) {
      await page.evaluate((at) => window.__squishyLook.closeup(true, at), l.at);
      await sleep(250);
      await shot(page, `limb_${name}_part${l.part}`);
    }
    await page.evaluate(() => window.__squishyLook.closeup(false));
  }
  if (hold) await send(page, { cmd: "range_hold", on: false });
  await page.keyboard.press("KeyR");
  await sleep(1000);
  row.afterR = await page.evaluate(HURT_ALL);
}

/**
 * The look of the injury on the sim's real torn limbs (--mode limbcheck): a leg tear at the
 * launcher, an arm tear at a barrier and a broken leg in a roll, each in the game's frame and close.
 */
async function limbcheck(port, report) {
  const browser = await launchBrowser(false);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    await sleep(1200);
    await send(page, { cmd: "set_preset", preset: 1 });
    await sleep(900);
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(900);
    const out = (report.limbs = {});
    const only = arg("--only", "");
    const cdp = await page.context().newCDPSession(page);
    for (const run of LIMB_RUNS) {
      if (only && !only.split(",").includes(run[0])) continue;
      for (const view of run[0].startsWith("legv") ? ["game"] : ["game", "close"]) {
        const row = (out[`${run[0]}_${view}`] = {});
        try {
          await limbRun(page, cdp, run, view, row);
        } catch (e) {
          row.failed = String(e).slice(0, 300);
          await cdp.send("Page.stopScreencast").catch(() => {});
          await page.evaluate(() => window.__squishyLook.closeup(false)).catch(() => {});
          await page.keyboard.press("KeyR").catch(() => {});
          await sleep(1000);
        }
        row.errorsSoFar = errors.length;
      }
    }
    report.errors = errors;
  } finally {
    await browser.close();
  }
}

/**
 * The planning view at ``dxM`` metres from the rig, about ``widthM`` metres wide: the wheel and the
 * D key, as a player. The view has its own limits: the frame that it reached goes in the result.
 */
async function planTo(page, dxM, widthM) {
  const rigX = await page.evaluate(() => window.__squishyLook.debug().view.rigX);
  await page.mouse.move(W / 2, H / 2);
  for (let i = 0; i < 40; i++) {
    const w = (await R(page)).frame.w;
    if (Math.abs(w - widthM) < 0.12 * widthM) break;
    await page.mouse.wheel(0, w > widthM ? -100 : 100);
    await sleep(140);
  }
  await sleep(500);
  const key = (await R(page)).frame.cx < rigX + dxM ? "KeyD" : "KeyA";
  const sign = key === "KeyD" ? 1 : -1;
  await page.keyboard.down(key);
  const t0 = Date.now();
  while (Date.now() - t0 < 25000) {
    if (sign * ((await R(page)).frame.cx - (rigX + dxM)) >= -0.5) break;
    await sleep(30);
  }
  await page.keyboard.up(key);
  // The lane at a quarter of the frame's height (the zoom is round the pointer, not round the lane)
  const rigY = await page.evaluate(() => window.__squishyLook.debug().view.rigY);
  const low = (f) => f.cy - (rigY + 0.25 * f.h);
  const f1 = (await R(page)).frame;
  if (Math.abs(low(f1)) > 0.04 * f1.h) {
    const kv = low(f1) > 0 ? "KeyS" : "KeyW";
    const sv = kv === "KeyS" ? 1 : -1;
    await page.keyboard.down(kv);
    const t1 = Date.now();
    while (Date.now() - t1 < 12000) {
      if (sv * low((await R(page)).frame) <= 0) break;
      await sleep(30);
    }
    await page.keyboard.up(kv);
  }
  await sleep(700);
  const f = (await R(page)).frame;
  return { at: +(f.cx - rigX).toFixed(1), w: +f.w.toFixed(1), h: +f.h.toFixed(1), lane: +((f.cy - rigY) / f.h).toFixed(2) };
}

/** The glide suit close to Boop and in the game's frame, spread and tucked. */
async function wingShots(page, key, tier, row) {
  await course(page, key, { ...FULL_KIT, glide: tier });
  await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [0.82, 26.0]);
  await waitFor(page, "() => window.__squishyRange.getState().phase === 'flight'", 6000);
  for (let i = 0; i < 200 && !((await R(page)).distM >= 12); i++) await sleep(25);
  await page.keyboard.down("Space");
  await sleep(420);
  await page.evaluate(() => window.__squishyLook.closeup(true));
  await sleep(130);
  await shot(page, `wings_t${tier}_spread`);
  row.spread = await page.evaluate(() => window.__squishyLook.stats().flight);
  await page.keyboard.up("Space");
  await sleep(320);
  await shot(page, `wings_t${tier}_tucked`);
  await page.evaluate(() => window.__squishyLook.closeup(false));
  await page.keyboard.down("Space");
  await sleep(300);
  await shot(page, `wings_t${tier}_game`);
  await page.keyboard.up("Space");
  row.phase = (await R(page)).phase;
  await page.keyboard.press("KeyR");
  await sleep(1100);
}

/**
 * The dress of the flight pieces and the painted worlds of the two long courses (--mode
 * flightlook): the launcher's frame, each piece in the planning view, the suit, and a clean flight.
 */
async function flightlook(port, report) {
  const browser = await launchBrowser(false);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    await sleep(1200);
    await send(page, { cmd: "set_preset", preset: 2 }); // Rubber, as in the flight's proof
    await sleep(900);
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(900);
    const out = (report.flightlook = {});
    const step = async (name, fn) => {
      const row = (out[name] = {});
      try {
        await fn(row);
      } catch (e) {
        row.failed = String(e).slice(0, 300);
        await page.keyboard.up("Space").catch(() => {});
        await page.keyboard.up("KeyD").catch(() => {});
        await page.evaluate(() => window.__squishyLook.closeup(false)).catch(() => {});
      }
      row.errorsSoFar = errors.length;
    };
    const look = () => page.evaluate(() => { const s = window.__squishyLook.stats(); return { stage: s.stage, quality: s.quality, calls: s.calls, triangles: s.triangles, flight: s.flight }; });
    const STILLS = {
      viaduct: [["fan", 60, 24], ["pier", 76, 40], ["gate", 118, 80], ["gate_near", 120, 44]],
      field: [["fan", 38, 22], ["pad", 63, 16], ["kicker", 85, 14], ["bouncer", 103, 16], ["section", 120, 80]],
    };
    const only = arg("--only", "");
    for (const key of ["viaduct", "field"]) {
      if (only && only !== key) continue;
      await step(`${key}_stills`, async (row) => {
        await course(page, key, FULL_KIT);
        await sleep(600);
        await shot(page, `fl_${key}_home`);
        row.home = await look();
        for (const [name, dx, w] of STILLS[key]) {
          row[name] = await planTo(page, dx, w);
          await shot(page, `fl_${key}_${name}`);
          row[name].look = await look();
        }
      });
      if (SOFT) continue; // a CPU renderer: the stills only
      await step(`${key}_flight`, (row) => flyClean(page, key, row, "look"));
      // The levels of the look, at the launcher's frame
      await step(`${key}_levels`, async (row) => {
        await course(page, key, FULL_KIT);
        for (const q of ["low", "medium", "high"]) {
          await page.evaluate((x) => window.__squishyLook.setQuality(x), q);
          await sleep(1300);
          await shot(page, `fl_${key}_level_${q}`);
          row[q] = await look();
        }
        await page.evaluate(() => window.__squishyLook.setQuality("auto"));
        await sleep(900);
      });
    }
    if (!only && !SOFT) {
      await step("wings_t2", (row) => wingShots(page, "field", 2, row));
      await step("wings_t1", (row) => wingShots(page, "field", 1, row));
    }
    report.errors = errors;
  } finally {
    await browser.close();
  }
}

/** The longest frames of hurt launches, from the launch to the card, with the time of each method and the new shader programs. */
async function costRuns(page, names) {
  const out = {};
  await page.evaluate(COST_INSTALL);
  for (const name of names) {
    const run = HURT_RUNS.find((r) => r[0] === name.replace(/_(again|noglobs|nohold)$/, ""));
    // Two variants, to find what a long frame comes from: the injury's objects not drawn, and no hold of the picture
    const variant = /_noglobs$/.test(name) ? "noglobs" : /_nohold$/.test(name) ? "nohold" : "";
    const setVariant = (v) =>
      page.evaluate((x) => {
        const L = window.__squishyLook.debug();
        L.hurt.group.visible = x !== "noglobs";
        if (x === "nohold" && !L.post.__hold) {
          L.post.__hold = L.post.hold;
          L.post.hold = () => {};
        } else if (x !== "nohold" && L.post.__hold) {
          L.post.hold = L.post.__hold;
          L.post.__hold = null;
        }
      }, v);
    try {
      await stage(page, run[1], run[2], run[3]);
      await setVariant(variant);
      await page.evaluate(() => (window.__cost.frames.length = 0));
      await launchRun(page, run);
      await page.waitForFunction(CARD_SEEN_NOW, null, { timeout: 12000, polling: 100 }).catch(() => {});
      await sleep(400);
      out[name] = await page.evaluate(() => {
        const f = window.__cost.frames;
        const first = f.findIndex((x) => x.beats > 0);
        const t0 = first >= 0 ? f[first].t : f[0].t;
        const order = f.map((x, i) => [x.dt, i]).sort((a, b) => b[0] - a[0]).slice(0, 4).map((x) => x[1]).sort((a, b) => a - b);
        const s = f.map((x) => x.dt).sort((a, b) => a - b);
        return {
          n: f.length,
          p50: s[Math.floor(s.length / 2)],
          max: s[s.length - 1],
          over25: f.filter((x) => x.dt > 25).length,
          programs: f.reduce((n, x) => n + Math.max(0, x.newPrograms), 0),
          beatFrame: first,
          long: order.map((i) => ({ i, afterBeatMs: f[i].t - t0, ...f[i], before: f[i - 1] ? f[i - 1].top : null })),
          // The frames round the longest one: [ms after the beat, frame time, hold, globs]
          round: f.slice(Math.max(0, order.reduce((m, i) => (f[i].dt > f[m].dt ? i : m), order[0]) - 4), order.reduce((m, i) => (f[i].dt > f[m].dt ? i : m), order[0]) + 5).map((x) => [x.t - t0, x.dt, x.hold, x.globs]),
        };
      });
      await page.keyboard.press("KeyR");
      await sleep(800);
    } catch (e) {
      out[name] = { failed: String(e).slice(0, 300) };
    }
    await setVariant("").catch(() => {});
  }
  await page.evaluate(() => (window.__cost.stop = true));
  return out;
}

async function hurtcheck(port, report) {
  const browser = await launchBrowser(false);
  try {
    const { page, errors, renderer } = await openPage(browser, port);
    report.renderer = renderer;
    await sleep(1200);
    await shot(page, "tog_room");
    // First, on this new page: the first knock-out and the first tear with no warm-up of the shaders
    report.warmOffSet = await page.evaluate(() => {
      const h = window.__squishyLook && window.__squishyLook.debug().hurt;
      if (!h) return false;
      h.warmOff = true;
      h._warmN = 0;
      return true;
    });
    if (!(await R(page)).on) await page.click("#btn-range");
    await sleep(900);
    report.costCold = await costRuns(page, ["s1_hard", "s4_bare_legs", "s1_hard_again", "s4_bare_legs_again"]);
    await page.evaluate(() => (window.__squishyLook.debug().hurt.warmOff = false));
    const seen = () => page.evaluate(`(${CARD_SEEN})()`);
    const waitClass = () => page.evaluate(() => document.querySelector("#range-card").classList.contains("rg-wait"));
    const out = (report.together = {});
    for (const name of ["s1_hard", "s4_bare_legs"]) {
      const run = HURT_RUNS.find((r) => r[0] === name);
      const row = (out[name] = {});
      try {
        await stage(page, run[1], run[2], run[3]);
        // 1. The beat, the hurt body, the late card
        await launchRun(page, run);
        await waitHurt(page);
        const tb = Date.now();
        await sleep(60);
        await shot(page, `tog_${name}_1_beat`);
        row.atBeat = { cardSeen: await seen(), hurt: await hurtNow(page) };
        await sleep(700);
        await shot(page, `tog_${name}_2_flight`);
        await page.waitForFunction(CARD_SEEN_NOW, null, { timeout: 9000, polling: 50 });
        row.cardAfterMs = Date.now() - tb;
        await sleep(1000); // its fade
        const st = await R(page);
        row.card = st.card;
        row.buttons = await page.evaluate(() => {
          const vis = (q) => { const e = document.querySelector(q); return Boolean(e && !e.hidden && e.getBoundingClientRect().width > 0); };
          const c = document.querySelector("#range-card");
          return { again: vis("#btn-range-again"), next: vis("#btn-range-next"), offer: vis("#btn-range-shop-offer"), opacity: getComputedStyle(c).opacity, tone: c.dataset.tone };
        });
        row.atCard = { phase: st.phase, hurt: await hurtNow(page) };
        await shot(page, `tog_${name}_3_card`);
        // 2. The pan after rest: the player looks back along the lane
        const cx0 = st.frame.cx;
        await page.keyboard.down("KeyA");
        await sleep(900);
        await page.keyboard.up("KeyA");
        await sleep(300);
        const sp = await R(page);
        row.pan = { movedM: +(sp.frame.cx - cx0).toFixed(2), look: sp.look && sp.look.active, card: Boolean(sp.card), hurt: await hurtNow(page) };
        await shot(page, `tog_${name}_4_pan`);
        // 3. The Shop from the card's offer, and back
        if (row.buttons.offer) {
          await page.click("#btn-range-shop-offer");
          await sleep(600);
          row.shopOpen = (await R(page)).shop.open;
          await shot(page, `tog_${name}_5_shop`);
          await page.keyboard.press("Escape");
          await sleep(500);
          const sb = await R(page);
          row.afterShop = { open: sb.shop.open, card: Boolean(sb.card), hurt: await hurtNow(page) };
        }
        // 4. R from the card
        await page.keyboard.press("KeyR");
        await sleep(1100);
        const s4 = await R(page);
        row.rFromCard = { phase: s4.phase, card: s4.card, waitClass: await waitClass(), hurt: await hurtNow(page) };
        await shot(page, `tog_${name}_6_again`);
        // 5. R in the flight, just after the break (the same stage: a new stage shows its opening
        // frame, and a key in that frame only skips it)
        await waitFor(page, HOME_ANY, 15000);
        await sleep(600);
        await launchRun(page, run);
        await waitHurt(page);
        await sleep(350);
        await page.keyboard.press("KeyR");
        await sleep(1300);
        const s5 = await R(page);
        row.rInFlight = { phase: s5.phase, card: s5.card, waitClass: await waitClass(), hurt: await hurtNow(page) };
        await shot(page, `tog_${name}_7_r_in_flight`);
        // 6. R while he lies there, before the card
        await waitFor(page, HOME_ANY, 15000);
        await sleep(600);
        await launchRun(page, run);
        await waitHurt(page);
        await sleep(1500);
        const before = await seen();
        await page.keyboard.press("KeyR");
        await sleep(1300);
        const s6 = await R(page);
        row.rBeforeCard = { cardWasSeen: before, phase: s6.phase, card: s6.card, waitClass: await waitClass(), hurt: await hurtNow(page) };
        await waitFor(page, HOME_ANY, 15000);
      } catch (e) {
        row.failed = String(e).slice(0, 300);
      }
    }
    // After the hurt runs, a clear run's card comes as usual
    try {
      await stage(page, 0);
      // A trace of the run: each change of the phase, of the card and of the injury, with its time
      await page.evaluate(() => {
        const T = (window.__trace = { rows: [], stop: false, last: "" });
        const t0 = performance.now();
        const step = () => {
          const s = window.__squishyRange.getState();
          const c = document.querySelector("#range-card");
          const row = [s.phase, c.hidden ? "hidden" : c.classList.contains("rg-wait") ? "waits" : "shown", window.__squishyLook.stats().hurt.kind || "-", s.lastRun ? s.lastRun.result : "-"].join(" ");
          if (row !== T.last) T.rows.push(`${Math.round(performance.now() - t0)} ms: ${row}`);
          T.last = row;
          if (!T.stop) requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      });
      await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [CLEAR[0][1], CLEAR[0][2]]);
      await waitFor(page, "() => window.__squishyRange.getState().phase === 'flight'", 6000);
      await waitFor(page, "() => window.__squishyRange.getState().phase === 'tally'", 20000);
      await sleep(2500);
      const sc = await R(page);
      out.clearAfter = { phase: sc.phase, card: sc.card, lastRun: sc.lastRun && { result: sc.lastRun.result, part: sc.lastRun.part, why: sc.lastRun.why, pay: sc.lastRun.pay }, seen: await seen(), hurt: await hurtNow(page), trace: await page.evaluate(() => { window.__trace.stop = true; return window.__trace.rows.slice(0, 40); }) };
      await shot(page, "tog_clear_card");
      await page.keyboard.press("KeyR");
      await sleep(800);
    } catch (e) {
      out.clearAfter = { failed: String(e).slice(0, 300) };
    }

    // What is drawn near his head after a hard hit
    report.marks = [];
    for (const name of ["s4_hard", "s6_bare_head"]) {
      const run = HURT_RUNS.find((r) => r[0] === name);
      try {
        await stage(page, run[1], run[2], run[3]);
        await launchRun(page, run);
        await waitHurt(page);
        const t0 = Date.now();
        for (const ms of [150, 400, 700, 1000, 1300, 1600, 2000]) {
          await sleep(Math.max(0, t0 + ms - Date.now()));
          const list = await page.evaluate(NEAR_HEAD);
          const b = await page.evaluate(() => window.__squishyRange.screenPoints().boop);
          const clip = { x: Math.max(0, Math.min(W - 240, Math.round(b.x) - 120)), y: Math.max(0, Math.min(H - 180, Math.round(b.y) - 90)), width: 240, height: 180 };
          await page.screenshot({ path: path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}marks_${name}_${ms}.png`), clip });
          report.marks.push({ name, ms, list });
        }
        await page.keyboard.press("KeyR");
        await sleep(800);
      } catch (e) {
        report.marks.push({ name, failed: String(e).slice(0, 300) });
      }
    }

    report.errors = errors;
    // A second new page, with the warm-up: the same first knock-out and first tear
    const two = await openPage(browser, port);
    await sleep(1200);
    if (!(await R(two.page)).on) await two.page.click("#btn-range");
    await sleep(900);
    report.costWarm = await costRuns(two.page, ["s1_hard", "s4_bare_legs"]);
    await two.page.evaluate(() => window.__squishyLook.setQuality("high"));
    await sleep(1500);
    report.costWarmHigh = await costRuns(two.page, ["s1_hard", "s4_bare_legs"]);
    report.errors = errors.concat(two.errors);
  } finally {
    await browser.close();
  }
  // A page with no frame limit, as the time measure of the hurt mode uses: its one long frame
  const free = await launchBrowser(true);
  try {
    const three = await openPage(free, port);
    await sleep(1200);
    if (!(await R(three.page)).on) await three.page.click("#btn-range");
    await sleep(900);
    report.costFree = await costRuns(three.page, ["s1_hard", "s4_bare_legs", "s1_hard_again", "s1_hard_noglobs", "s1_hard_nohold"]);
    report.errors = report.errors.concat(three.errors);
  } finally {
    await free.close();
  }
}

// ---------------------------------------------------------------------------
// uilook: the interface in pictures, at two page sizes
// ---------------------------------------------------------------------------

const UI_SIZES = [
  [1920, 1080],
  [1366, 768],
];
// A save with two stages cleared (the Spring Cannon comes with the second), the Thick Band, the Hard
// Hat and $70: the Shop then shows a worn tier, an owned one, one to buy and ones with not the money yet
const UI_SAVE = {
  wallet: {
    format: "squishy-range-wallet",
    version: 1,
    cents: 7000,
    earned_cents: 14500,
    spent_cents: 7500,
    progress: { kit: { sling: 1, helmet: 1 }, cleared: { s1: 1, s2: 1 }, runs: 9 },
  },
  best: {},
  best_goal: {},
};

/** What the bar holds and whether it fits: its visible parts, and the part that sticks out, if any. */
const BAR_FIT = () => {
  const strip = document.querySelector(".rg-strip");
  const sys = document.querySelector(".hud-top .action-card");
  const band = document.querySelector(".rg-band");
  const sr = strip.getBoundingClientRect();
  const parts = [];
  let over = 0;
  let prevRight = -1;
  let clash = 0;
  for (const c of strip.children) {
    const r = c.getBoundingClientRect();
    if (!r.width || getComputedStyle(c).display === "none") continue;
    if (c.classList.contains("rg-spacer")) continue;
    parts.push(`${c.id || c.className.split(" ").slice(-1)[0]}:${Math.round(r.width)}`);
    over = Math.max(over, Math.round(r.right - sr.right));
    if (prevRight >= 0 && r.left < prevRight - 0.5) clash += 1;
    prevRight = r.right;
  }
  const texts = [];
  for (const b of sys ? sys.querySelectorAll("button") : []) if (b.getBoundingClientRect().width) texts.push(b.id);
  // How much of the stage's name is cut (px), and which buttons show a first-time cue
  const nm = strip.querySelector(".rg-stage b");
  let nameCut = 0;
  if (nm && nm.getBoundingClientRect().width) {
    const rg = document.createRange();
    rg.selectNodeContents(nm);
    nameCut = Math.max(0, Math.round(rg.getBoundingClientRect().width - nm.getBoundingClientRect().width));
  }
  const cues = [...strip.querySelectorAll("button")].filter((b) => b.querySelector("i.rg-cue") && b.getBoundingClientRect().width).map((b) => b.id);
  const money = strip.querySelector(".rm-pill");
  return { band: Math.round(band.getBoundingClientRect().height), stripW: Math.round(sr.width), sysLeft: sys ? Math.round(sys.getBoundingClientRect().left) : -1, stripRight: Math.round(sr.right), over, clash, nameCut, cues, money: money && money.getBoundingClientRect().width ? money.textContent : null, parts, sys: texts };
};

/**
 * uilook: the bar on a short stage and on both long stages, the stage list and the loadout panel,
 * the Shop in four states, the card for a clear and for a failed run, and the aim gauge on each of
 * the eight backgrounds, and the first-time cues with the card's offer of the long stages (the last
 * stage's clear). Each picture at 1920 by 1080 and at 1366 by 768, through the Room entry.
 * ``--only bar,shop,card,gauge,long`` takes a part of it.
 */
async function uilook(port, report) {
  const browser = await launchBrowser(false);
  const out = (report.uilook = {});
  const only = arg("--only", "");
  const want = (k) => !only || only.split(",").includes(k);
  const allErrors = [];
  const open = async (save) => {
    const ctx = await browser.newContext({ viewport: { width: UI_SIZES[0][0], height: UI_SIZES[0][1] }, deviceScaleFactor: 1 });
    if (save) await ctx.addInitScript((v) => window.localStorage.setItem("squishy_range_v1", JSON.stringify(v)), save);
    const page = await ctx.newPage();
    page.on("console", (m) => m.type() === "error" && allErrors.push(m.text()));
    page.on("pageerror", (e) => allErrors.push(String(e)));
    await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: "domcontentloaded" });
    await waitFor(page, "() => window.__squishy && window.__squishy.connectionState === 'ready'", 30000);
    await waitFor(page, "() => window.__squishyRange && document.getElementById('btn-range')", 10000);
    report.renderer = await page.evaluate(() => window.__squishy.renderer);
    await sleep(1200);
    // The Room entry. The server keeps the Range on from the page before: leave it first
    if ((await R(page)).on) {
      await send(page, { cmd: "range", on: false });
      await waitFor(page, "() => !window.__squishyRange.getState().on", 8000);
      await sleep(600);
    }
    await page.click("#btn-range");
    await waitFor(page, "() => window.__squishyRange.getState().on", 8000);
    for (let i = 0; i < 40 && !(await page.evaluate(`(${HOME_ANY})()`)); i++) {
      await page.keyboard.press("Shift");
      await sleep(300);
    }
    await sleep(1200);
    return { ctx, page };
  };
  const size = async (page, w, h) => {
    await page.setViewportSize({ width: w, height: h });
    await sleep(700);
  };
  const png = (page, name, w) => page.screenshot({ path: path.join(OUT_DIR, `${TAG ? TAG + "_" : ""}ui_${name}_${w}.png`) });
  /** A still thing: one picture at each size. ``row[w]`` gets the bar's fit. */
  const both = async (page, name, row = null) => {
    for (const [w, h] of UI_SIZES) {
      await size(page, w, h);
      await png(page, name, w);
      if (row) row[w] = await page.evaluate(BAR_FIT);
    }
    await size(page, ...UI_SIZES[0]);
  };
  /** A held pull (a real mouse drag): ``fn`` runs while it is held. Escape ends it with no launch. */
  const held = async (page, angle, frac, fn) => {
    const pts = await page.evaluate(() => window.__squishyRange.screenPoints());
    const a = (angle * Math.PI) / 180;
    await page.mouse.move(pts.boop.x, pts.boop.y);
    await page.mouse.down();
    await page.mouse.move(pts.boop.x - Math.cos(a) * pts.dragPx * frac, pts.boop.y + Math.sin(a) * pts.dragPx * frac, { steps: 10 });
    await sleep(500);
    try {
      await fn();
    } finally {
      await page.keyboard.press("Escape");
      await page.mouse.up();
      await sleep(350);
    }
  };
  const step = async (name, fn) => {
    const row = (out[name] = {});
    try {
      await fn(row);
    } catch (e) {
      row.failed = String(e).slice(0, 300);
    }
    row.errorsSoFar = allErrors.length;
  };
  const shopOpen = async (page, on) => {
    const is = await page.evaluate(() => !document.getElementById("range-shop").hidden);
    if (is !== on) await page.click(on ? "#btn-range-shop" : "#btn-shop-close");
    await sleep(350);
  };
  const shopStates = (page) =>
    page.evaluate(() => {
      const m = window.__squishyRange.getState().shop.model;
      const o = {};
      for (const c of m ? m.classes : []) for (const it of c.items) o[it.key] = it.tiers.map((t) => t.state).join(",") + (it.locked ? " locked" : "");
      return o;
    });
  const launch = (page, pull, ang) => page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [pull, ang]);
  const cardSeen = (page, ms = 30000) => page.waitForFunction(CARD_SEEN_NOW, null, { timeout: ms, polling: 50 });
  const cardText = (page) => page.evaluate(() => document.getElementById("range-card").innerText.replace(/\s+/g, " ").trim());

  try {
    // ---- A new game: no money, the Sling only ------------------------------------------------
    {
      const { ctx, page } = await open(null);
      if (want("bar"))
        await step("bar_stage1", async (row) => {
          await both(page, "bar_stage1", row);
        });
      if (want("shop"))
        await step("shop_new", async (row) => {
          await shopOpen(page, true);
          row.states = await shopStates(page);
          await both(page, "shop_new");
          await shopOpen(page, false);
        });
      if (want("gauge"))
        await step("gauge_stage1", async (row) => {
          for (const [w, h] of UI_SIZES) {
            await size(page, w, h);
            await held(page, CLEAR[0][2], 0.75, async () => {
              await png(page, "gauge_s1", w);
              row[w] = Boolean((await R(page)).gauge);
            });
          }
          await size(page, ...UI_SIZES[0]);
        });
      if (want("card"))
        await step("card_clear", async (row) => {
          await launch(page, CLEAR[0][1], CLEAR[0][2]);
          await cardSeen(page);
          await sleep(900);
          row.text = await cardText(page);
          row.result = (await R(page)).lastRun?.result;
          await both(page, "card_clear");
          // Again: the gauge then has the last shot's marks
          await page.click("#btn-range-again");
          await waitFor(page, HOME_ANY, 15000);
          await sleep(900);
          await held(page, CLEAR[0][2] + 12, 0.95, async () => {
            await png(page, "gauge_s1_last", UI_SIZES[0][0]);
          });
        });
      await ctx.close();
    }

    // ---- A game in progress: the save ----------------------------------------------------------
    {
      const { ctx, page } = await open(UI_SAVE);
      if (want("shop"))
        await step("shop_some", async (row) => {
          await send(page, { cmd: "range_level", level: 2 });
          await page.waitForFunction(() => Number(window.__squishyRange.getState().level) === 2, null, { timeout: 8000, polling: 50 }).catch(() => {});
          for (let i = 0; i < 40 && !(await page.evaluate(`(${HOME_ANY})()`)); i++) {
            await page.keyboard.press("Shift");
            await sleep(300);
          }
          await sleep(900);
          row.money = (await R(page)).money;
          await shopOpen(page, true);
          row.states = await shopStates(page);
          await both(page, "shop_some");
          // A buy, and one piece of gear taken off: owned and not worn
          await page.click("#shop-buy-kneepads").catch((e) => (row.buy = String(e).slice(0, 120)));
          await sleep(700);
          await page.click("#shop-wear-helmet-0").catch((e) => (row.off = String(e).slice(0, 120)));
          await sleep(700);
          row.after = await shopStates(page);
          row.moneyAfter = (await R(page)).money;
          await both(page, "shop_bought");
          await shopOpen(page, false);
        });
      if (want("bar"))
        await step("bar_stage3", async (row) => {
          await both(page, "bar_stage3", row);
          await page.click("#btn-range-stages");
          await sleep(350);
          await both(page, "bar_stages_list");
          await page.keyboard.press("Escape");
          await sleep(250);
        });
      await ctx.close();
    }

    // ---- The test kit: each stage and both long courses -----------------------------------------
    {
      const { ctx, page } = await open(null);
      await send(page, { cmd: "set_preset", preset: 2 });
      await sleep(600);
      const places = [1, 2, 3, 4, 5, "viaduct", "field"];
      for (const lv of places) {
        const key = typeof lv === "string" ? lv : `s${lv + 1}`;
        if (!want("gauge") && !want("bar") && !(want("shop") && lv === "viaduct")) continue;
        await step(`place_${key}`, async (row) => {
          await stage(page, lv, typeof lv === "string" ? FULL_KIT : {});
          const ang = typeof lv === "string" ? 30 : CLEAR[lv][2];
          if (want("bar") && (lv === 5 || typeof lv === "string")) {
            await both(page, `bar_${key}`, row);
            await page.click("#btn-range-loadout");
            await sleep(350);
            await both(page, `bar_${key}_loadout`);
            await page.keyboard.press("Escape");
            await sleep(250);
          }
          if (want("shop") && lv === "viaduct") {
            await shopOpen(page, true);
            row.states = await shopStates(page);
            await both(page, "shop_free");
            await shopOpen(page, false);
          }
          if (want("gauge")) {
            for (const [w, h] of UI_SIZES) {
              await size(page, w, h);
              await held(page, ang, lv === 4 ? 1.0 : 0.7, async () => {
                await png(page, `gauge_${key}`, w);
                row[`gauge${w}`] = Boolean((await R(page)).gauge);
                // The bar during the aim: nothing over its end, and the stage's name whole
                const f = await page.evaluate(BAR_FIT);
                row[`aim${w}`] = { over: f.over, clash: f.clash, nameCut: f.nameCut };
              });
            }
            await size(page, ...UI_SIZES[0]);
          }
        });
      }
      // The bar in a flight on each long course (the map and the distance), and the card after it
      if (want("bar") || want("card"))
        for (const key of ["viaduct", "field"]) {
          for (const [w, h] of UI_SIZES) {
            await step(`fly_${key}_${w}`, async (row) => {
              await size(page, w, h);
              await course(page, key, FULL_KIT);
              const [pull, ang] = key === "field" ? [0.82, 26.0] : [0.8, 24.0];
              await launch(page, pull, ang);
              await waitFor(page, "() => window.__squishyRange.getState().phase === 'flight'", 6000).catch(() => {});
              await page.keyboard.down("Space");
              await sleep(2600);
              await png(page, `bar_${key}_fly`, w);
              row.fit = await page.evaluate(BAR_FIT);
              await sleep(1500);
              await page.keyboard.up("Space");
              await cardSeen(page, 60000);
              await sleep(900);
              row.text = await cardText(page);
              await png(page, `card_${key}`, w);
              await page.keyboard.press("KeyR");
              await sleep(600);
            });
          }
          await size(page, ...UI_SIZES[0]);
        }
      // A failed run: a torn leg at the cannon (the look's own beat and hold: its time goes in the report)
      if (want("card"))
        await step("card_fail", async (row) => {
          await send(page, { cmd: "set_preset", preset: 1 });
          await stage(page, 3, { helmet: 1, kneepads: 0, sling: 1, cannon: 2, chestpad: 1, glide: 0 }, "cannon");
          await launch(page, 0.8, 12.0);
          await cardSeen(page, 30000);
          await sleep(900);
          row.text = await cardText(page);
          row.hurt = await page.evaluate(() => { const h = window.__squishyLook.stats().hurt; return { kind: h.kind, gave: h.gave, heldAt: h.heldAt, free: h.free }; });
          await both(page, "card_fail");
        });
      await ctx.close();
    }
    // ---- The first-time cues and the long stages (a new browser: no cue was seen) ---------------
    if (want("long")) {
      const { ctx, page } = await open(null);
      await step("long_offer", async (row) => {
        await send(page, { cmd: "set_preset", preset: 1 });
        await sleep(600);
        await stage(page, 5);
        row.before = await page.evaluate(BAR_FIT);
        await both(page, "cue_loadout");
        // The last stage's clear: the card offers the first long stage, and Stages gets its cue
        for (const [pull, ang] of [[0.9, 5], [0.9, 4], [0.92, 4], [0.88, 4], [0.95, 5], [0.9, 6]]) {
          await launch(page, pull, ang);
          await cardSeen(page, 40000);
          await sleep(900);
          row.card = await page.evaluate(() => { const c = document.getElementById("range-card"); return { tone: c.dataset.tone, long: c.dataset.long, text: c.innerText.replace(/\s+/g, " ").trim() }; });
          row.launch = [pull, ang];
          if (row.card.tone === "clear") break;
          await page.keyboard.press("KeyR");
          await waitFor(page, HOME_ANY, 15000);
          await sleep(900);
        }
        await both(page, "card_long");
        row.after = await page.evaluate(BAR_FIT);
        await page.click("#btn-range-stages");
        await sleep(400);
        row.list = await page.evaluate(() => { const d = document.getElementById("range-drawer"); return { head: Boolean(d.querySelector(".rg-drawer-head")), cue: Boolean(d.querySelector(".rg-drawer-head i.rg-cue")), text: d.innerText.replace(/\s+/g, " ").trim() }; });
        await both(page, "stages_long");
        await page.keyboard.press("Escape");
        await sleep(250);
        // Enter takes the card's offer: the first long stage opens, and the cue is done
        await page.keyboard.press("Enter");
        await page.waitForFunction(() => Boolean(window.__squishyRange.getState().course), null, { timeout: 8000, polling: 50 }).catch(() => {});
        for (let i = 0; i < 40 && !(await page.evaluate(`(${HOME_ANY})()`)); i++) {
          await page.keyboard.press("Shift");
          await sleep(300);
        }
        await sleep(900);
        row.course = (await R(page)).course;
        row.onCourse = await page.evaluate(BAR_FIT);
        await both(page, "bar_long_after");
      });
      await ctx.close();
    }
    report.errors = allErrors;
  } finally {
    await browser.close();
  }
}

const MAT_NAMES = ["jelly", "gummy", "rubber", "dough"];

/**
 * restfind: a hurt Boop at rest, on each of the eight backgrounds with each of the four materials,
 * at 1920 by 1080 (a broken leg: the drops and the pool) and at 1366 by 768 (a knock-out: no pool).
 * The launch is soft, so he comes to rest near the launcher at the stage's own start zoom. The
 * injury is the look's only (``__squishyLook.injure``): the sim does not change. Each picture has
 * the squint check's marks (tests/tools_mac/squint.py): is Boop among the first places of the eye?
 * ``--only s1,viaduct`` takes a part of the places.
 */
async function restfind(port, report) {
  const browser = await launchBrowser(false);
  const out = (report.restfind = {});
  const only = arg("--only", "");
  const allErrors = [];
  try {
    const ctx = await browser.newContext({ viewport: { width: UI_SIZES[0][0], height: UI_SIZES[0][1] }, deviceScaleFactor: 1 });
    const page = await ctx.newPage();
    page.on("console", (m) => m.type() === "error" && allErrors.push(m.text()));
    page.on("pageerror", (e) => allErrors.push(String(e)));
    await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: "domcontentloaded" });
    await waitFor(page, "() => window.__squishy && window.__squishy.connectionState === 'ready'", 30000);
    await waitFor(page, "() => window.__squishyRange && document.getElementById('btn-range')", 10000);
    report.renderer = await page.evaluate(() => window.__squishy.renderer);
    await sleep(1200);
    await page.click("#btn-range"); // the Room entry
    await waitFor(page, "() => window.__squishyRange.getState().on", 8000);
    for (const [w, h] of UI_SIZES) {
      await page.setViewportSize({ width: w, height: h });
      await sleep(700);
      const kind = w === UI_SIZES[0][0] ? "pop" : "ko";
      for (const lv of [0, 1, 2, 3, 4, 5, "viaduct", "field"]) {
        const key = typeof lv === "string" ? lv : `s${lv + 1}`;
        if (only && !only.split(",").includes(key)) continue;
        await stage(page, lv, typeof lv === "string" ? FULL_KIT : {});
        for (let m = 0; m < MAT_NAMES.length; m++) {
          const name = `find_${key}_${MAT_NAMES[m]}_${w}`;
          const row = (out[name] = { kind });
          try {
            await send(page, { cmd: "set_preset", preset: m });
            await page.waitForFunction((n) => Boolean(document.getElementById(`btn-range-mat-${n}`)?.classList.contains("on")), MAT_NAMES[m], { timeout: 5000, polling: 50 }).catch(() => {});
            await waitFor(page, HOME_ANY, 15000);
            await sleep(700);
            await page.evaluate(() => window.__squishyRange.launch(0.3, 30));
            await sleep(350);
            await page.evaluate((k) => (k === "ko" ? window.__squishyLook.injure(1, "ko") : window.__squishyLook.injure(5, "pop", "crush")), kind);
            await page.waitForFunction(CARD_SEEN_NOW, null, { timeout: 30000, polling: 50 });
            await sleep(2200);
            await shotAt(page, name, report);
            const st = await page.evaluate(() => { const k = window.__squishyLook.stats().hurt; const s = window.__squishyRange.getState(); return { find: k.find, ring: k.ring, pool: k.pool, material: (document.querySelector("#range-materials .on") || {}).id || "", boopPx: s.boopPx, zoom: s.frame.w / 10 }; });
            Object.assign(row, st);
          } catch (e) {
            row.failed = String(e).slice(0, 300);
          }
          await page.keyboard.press("KeyR");
          await sleep(700);
        }
      }
    }
    await ctx.close();
    report.errors = allErrors;
  } finally {
    await browser.close();
  }
}

/**
 * hitlook: the real pieces of a broken barrier, the cracks of a near miss and the replay's frame, in
 * real runs through the Room entry at both sizes. Each run: a picture at the break, one with the
 * pieces in flight and one with the card. Two runs play the replay from the card's control and take
 * two pictures of it. The recipes are the sim team's (tests/e2e/range_hit_shots.py).
 * ``--only brick,jelly`` takes a part of the runs.
 */
const HIT_K1 = { helmet: 1, kneepads: 1, sling: 1, cannon: 2, chestpad: 1 };
const HIT_K6 = { helmet: 2, kneepads: 2, sling: 1, cannon: 3, chestpad: 2 };
const HIT_RUNS = [
  { name: "card", level: 0, kit: {}, launcher: "sling", pull: 0.7, angle: 20 },
  { name: "cardcrack", level: 0, kit: {}, launcher: "sling", pull: 0.52, angle: 20 },
  { name: "glass", level: 1, kit: { helmet: 1 }, launcher: "sling", pull: 0.7, angle: 65 },
  { name: "wood", level: 4, kit: { helmet: 2, kneepads: 1, sling: 1, cannon: 2, chestpad: 1 }, launcher: "cannon", pull: 0.8, angle: -6 },
  { name: "brick", level: 3, kit: HIT_K1, launcher: "cannon", pull: 0.85, angle: 12, replay: true },
  { name: "crack", level: 3, kit: HIT_K1, launcher: "cannon", pull: 0.6, angle: 12 },
  { name: "jelly", level: 5, material: 0, kit: HIT_K6, launcher: "cannon", pull: 1.0, angle: 5, replay: true },
  { name: "s6", level: 5, kit: HIT_K6, launcher: "cannon", pull: 0.85, angle: 5 },
];
const HIT_STATE = `() => { const s = window.__squishyRange.getState(); const k = window.__squishyLook.stats().hurt; const c = document.querySelector('#range-card');
  return { phase: s.phase, slabs: s.slabs, hit: Boolean(s.slabHitBoop), cracks: Boolean(s.cracks), replay: Boolean(s.replay && s.replay.active), frame: document.body.classList.contains('rg-replay'),
    card: Boolean(c && !c.hidden), line: c ? c.querySelector('.rg-line').textContent : '', smears: k.smears, pool: k.pool }; }`;

async function hitlook(port, report) {
  const browser = await launchBrowser(false);
  const out = (report.hitlook = {});
  const only = arg("--only", "");
  const allErrors = [];
  try {
    const ctx = await browser.newContext({ viewport: { width: UI_SIZES[0][0], height: UI_SIZES[0][1] }, deviceScaleFactor: 1 });
    const page = await ctx.newPage();
    page.on("console", (m) => m.type() === "error" && allErrors.push(m.text()));
    page.on("pageerror", (e) => allErrors.push(String(e)));
    await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: "domcontentloaded" });
    await waitFor(page, "() => window.__squishy && window.__squishy.connectionState === 'ready'", 30000);
    await waitFor(page, "() => window.__squishyRange && document.getElementById('btn-range')", 10000);
    report.renderer = await page.evaluate(() => window.__squishy.renderer);
    await sleep(1200);
    await page.click("#btn-range"); // the Room entry
    await waitFor(page, "() => window.__squishyRange.getState().on", 8000);
    const state = () => page.evaluate(`(${HIT_STATE})()`);
    for (const [w, h] of UI_SIZES) {
      await page.setViewportSize({ width: w, height: h });
      await sleep(700);
      for (const run of HIT_RUNS) {
        if (only && !only.split(",").includes(run.name)) continue;
        const name = `hit_${run.name}_${w}`;
        const row = (out[name] = {});
        try {
          await send(page, { cmd: "set_preset", preset: run.material ?? 1 });
          await stage(page, run.level, { glide: 0, ...run.kit }, run.launcher);
          await page.evaluate(([p, a]) => window.__squishyRange.launch(p, a), [run.pull, run.angle]);
          const t0 = Date.now();
          let st = await state();
          while (Date.now() - t0 < 9000 && !st.slabs && !st.cracks && !(st.phase === "tally" && st.card)) {
            await sleep(25);
            st = await state();
          }
          row.firstMs = Date.now() - t0;
          await sleep(90);
          await shot(page, `${name}_a`);
          await sleep(380);
          await shot(page, `${name}_b`);
          let most = st.slabs || 0;
          let hit = st.hit;
          while (Date.now() - t0 < 14000) {
            st = await state();
            most = Math.max(most, st.slabs || 0);
            hit = hit || st.hit;
            if (st.phase === "tally" && st.card) break;
            await sleep(60);
          }
          await sleep(1500);
          await shot(page, `${name}_card`);
          st = await state();
          Object.assign(row, { slabs: most, hitBoop: hit, cracks: st.cracks, card: st.card, line: st.line, smears: st.smears, endMs: Date.now() - t0 - 1500 });
          if (run.replay) {
            await page.click("#btn-range-replay");
            await sleep(900);
            await shot(page, `${name}_v1`);
            const mid = await state();
            await sleep(1700);
            await shot(page, `${name}_v2`);
            await page.waitForFunction(`(${HIT_STATE})().replay === false`, null, { timeout: 8000, polling: 50 });
            await sleep(500);
            const end = await state();
            Object.assign(row, { replayOn: mid.replay, replayFrame: mid.frame, replayCardAway: !mid.card, cardBack: end.card, frameOff: !end.frame, smearsBack: end.smears });
          }
        } catch (e) {
          row.failed = String(e).slice(0, 300);
        }
        await page.keyboard.press("KeyR");
        await sleep(800);
      }
    }
    await ctx.close();
    report.errors = allErrors;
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
    if (MODE === "cpu") await cpu(port, report);
    if (MODE === "shots" || MODE === "all") await shots(port, report);
    if (MODE === "times" || MODE === "all") await times(port, report);
    if (MODE === "hurt") await hurt(port, report);
    if (MODE === "hurtcheck") await hurtcheck(port, report);
    if (MODE === "flightcheck") await flightcheck(port, report);
    if (MODE === "flightlook") await flightlook(port, report);
    if (MODE === "limbcheck") await limbcheck(port, report);
    if (MODE === "uilook") await uilook(port, report);
    if (MODE === "restfind") await restfind(port, report);
    if (MODE === "hitlook") await hitlook(port, report);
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
