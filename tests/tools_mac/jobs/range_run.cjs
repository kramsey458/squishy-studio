// The Range, played in a browser by a scripted one-finger player (docs/GAME.md "The Range").
//
// Runs on a helper Mac via scripts/mac_job.py (or on any computer with Playwright):
//   node tests/tools_mac/jobs/range_run.cjs --dir dist/preview --out out/range_run --size 390x844 --loops 20
//   node tests/tools_mac/jobs/range_run.cjs --url http://127.0.0.1:47800/ --out out/range_run --size 1280x720
//
// Per size it measures:
//   G1  the full loop (fling out of the room, hold = spread, let go = tuck, tally, Again) --loops times,
//       one finger (touch on a phone size, the mouse on a desktop size), and the console errors.
//   G5  the side scroll during each run (camera roll, pitch and FOV; acceleration, jerk and the sign of the
//       x speed from the camera's own state and from the frame positions; Boop in the middle 60 % of the width),
//       and the sandbox camera for 60 s of play in the room (--sandbox-s).
//   G6  experimental views off by default, locked by Reduced Motion; Behind and Eyes: horizon and turn speed.
//   G7  frame rate during the runs.
//   G8  screenshots of each element and gesture (--shots).
// With --video it records the page and writes the seconds of the first launch and tally (to cut the video).
//
// Time limits: every wait has one. --budget-s (default 420) is the whole run: no new loop starts when the
// rest of the run would not fit, and at the budget plus 40 s the script writes a partial report and exits
// (code 4). Start the Mac job with --max-minutes 8 and one size per job.
"use strict";

const http = require("http");
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const has = (name) => process.argv.includes(name);

const DIST_DIR = arg("--dir", "") ? path.resolve(arg("--dir", "")) : "";
const URL_ARG = arg("--url", "");
const OUT = path.resolve(arg("--out", "out/range_run"));
const SIZE = arg("--size", "1280x720");
const [W, H] = SIZE.split("x").map(Number);
const PHONE = W < 600;
const LOOPS = Number(arg("--loops", "20"));
const SANDBOX_S = Number(arg("--sandbox-s", "60"));
const SHOTS = has("--shots");
const VIDEO = has("--video");
const VIEWS = !has("--no-views");
const BUDGET_S = Number(arg("--budget-s", "420"));
const GPU = has("--cpu")
  ? ["--disable-gpu"]
  : ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
const MOUNT_PREFIX = "/squishy-studio/";
const TAG = `${W}x${H}`;

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".py": "text/plain; charset=utf-8",
  ".bin": "application/octet-stream",
  ".npz": "application/octet-stream",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".wasm": "application/wasm",
};

function startStaticServer(rootDir) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const urlPath = decodeURIComponent((req.url || "/").split("?")[0]);
      if (!urlPath.startsWith(MOUNT_PREFIX)) {
        res.writeHead(404);
        res.end("Not found");
        return;
      }
      let rel = urlPath.slice(MOUNT_PREFIX.length);
      if (!rel || rel.endsWith("/")) rel += "index.html";
      const filePath = path.resolve(rootDir, rel);
      if (!filePath.startsWith(rootDir + path.sep) && filePath !== rootDir) {
        res.writeHead(403);
        res.end("Forbidden");
        return;
      }
      fs.readFile(filePath, (err, data) => {
        if (err) {
          res.writeHead(404);
          res.end("Not found");
          return;
        }
        res.writeHead(200, { "Content-Type": MIME[path.extname(filePath).toLowerCase()] || "application/octet-stream", "Cache-Control": "no-cache" });
        res.end(data);
      });
    });
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => resolve({ server, url: `http://127.0.0.1:${server.address().port}${MOUNT_PREFIX}` }));
  });
}

const sleep = (page, ms) => page.waitForTimeout(ms);

async function main() {
  fs.mkdirSync(OUT, { recursive: true });
  const shotDir = path.join(OUT, "range_shots");
  if (SHOTS) fs.mkdirSync(shotDir, { recursive: true });
  let staticSrv = null;
  let url = URL_ARG;
  if (!url) {
    staticSrv = await startStaticServer(DIST_DIR);
    url = staticSrv.url;
  }
  const rep = { size: TAG, url, loops: [], console_errors: [], shots: [], marks: {} };
  const t0 = Date.now();
  const mark = (k) => {
    if (rep.marks[k] == null) rep.marks[k] = (Date.now() - t0) / 1000;
  };
  const left = () => BUDGET_S - (Date.now() - t0) / 1000;
  // Hard limit: a hung page (an evaluate with no answer) must not hold the Mac slot
  const hard = setTimeout(() => {
    try {
      fs.writeFileSync(
        path.join(OUT, `range_run_${TAG}.partial.json`),
        JSON.stringify({ size: TAG, budget_s: BUDGET_S, marks: rep.marks, console_errors: rep.console_errors.slice(0, 20),
          loops: rep.loops.map((l) => ({ ...l, samples: undefined })) }, null, 1)
      );
    } catch (e) {
      // nothing more to save
    }
    console.log(`${TAG}: hard time limit (${BUDGET_S + 40} s) reached, partial report written`);
    process.exit(4);
  }, (BUDGET_S + 40) * 1000);

  const browser = await chromium.launch({ headless: true, channel: "chromium", args: GPU });
  const ctx = await browser.newContext({
    viewport: { width: W, height: H },
    deviceScaleFactor: PHONE ? 2 : 1,
    hasTouch: PHONE,
    isMobile: PHONE,
    ...(VIDEO ? { recordVideo: { dir: OUT, size: { width: W, height: H } } } : {}),
  });
  const page = await ctx.newPage();
  page.on("console", (m) => {
    if (m.type() === "error") rep.console_errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => rep.console_errors.push("pageerror: " + String((e && e.stack) || e).slice(0, 700)));
  const cdp = PHONE ? await ctx.newCDPSession(page) : null;

  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
  await page.waitForFunction(
    () => window.__squishy && window.__squishy.connectionState === "ready" && window.__squishy.getBodyScreenBounds(0) && window.__squishyRange,
    null,
    { timeout: 150000 }
  );
  await sleep(page, 1200);
  mark("ready");

  // ---- one-finger primitives --------------------------------------------------------------
  async function down(x, y) {
    if (PHONE) await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: Math.round(x), y: Math.round(y), id: 1 }] });
    else {
      await page.mouse.move(x, y);
      await page.mouse.down();
    }
  }
  async function move(x, y) {
    if (PHONE) await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: Math.round(x), y: Math.round(y), id: 1 }] });
    else await page.mouse.move(x, y);
  }
  async function up(x, y) {
    if (PHONE) await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [{ x: Math.round(x), y: Math.round(y), id: 1 }] });
    else await page.mouse.up();
  }
  async function tap(x, y) {
    await down(x, y);
    await sleep(page, 60);
    await up(x, y);
  }
  async function tapEl(sel) {
    const box = await page.evaluate((s) => {
      const e = document.querySelector(s);
      if (!e || e.hidden) return null;
      const r = e.getBoundingClientRect();
      return r.width > 0 ? { x: r.left + r.width / 2, y: r.top + r.height / 2 } : null;
    }, sel);
    if (!box) return false;
    await tap(box.x, box.y);
    return true;
  }
  const rs = () => page.evaluate(() => window.__squishyRange.getState());
  const shot = async (name) => {
    if (!SHOTS) return;
    const f = path.join(shotDir, `${TAG}_${name}.png`);
    await page.screenshot({ path: f });
    rep.shots.push(path.basename(f));
  };
  async function waitPhase(want, ms) {
    const tEnd = Date.now() + ms;
    while (Date.now() < tEnd) {
      const s = await rs();
      if (want.includes(s.phase)) return s;
      await sleep(page, 50);
    }
    return rs();
  }

  /** A fling with the hand (the sandbox): press on Boop, pull back left, flick up and to the right. */
  async function fling(k) {
    const b = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    if (!b) return false;
    const x0 = b.cx;
    const y0 = b.cy;
    const span = PHONE ? W * 0.62 : W * 0.4;
    const lift = PHONE ? H * 0.1 : H * 0.2;
    await down(x0, y0);
    await sleep(page, 40);
    for (let i = 1; i <= 6; i++) {
      await move(x0 - (span * 0.25 * i) / 6, y0 - (lift * 0.3 * i) / 6);
      await sleep(page, 30);
    }
    const sx = x0 - span * 0.25;
    const sy = y0 - lift * 0.3;
    const steps = 9 + (k % 3);
    for (let i = 1; i <= steps; i++) {
      await move(sx + (span * 1.25 * i) / steps, sy - (lift * i) / steps);
      await sleep(page, 16);
    }
    await up(sx + span * 1.25, sy - lift);
    return true;
  }

  /** The Range's slingshot: press Boop, pull back down and left (angle 30 to 50 deg), let go. */
  let slingShot = false;
  async function sling(k, pullFrac = 1.0) {
    const b = await page.evaluate(() => {
      const st = window.__squishyRange.getState();
      return st.on && st.phase === "room" ? window.__squishy.getBodyScreenBounds(0) : null;
    });
    if (!b) return false;
    const full = Math.max(90, Math.min(240, 0.3 * Math.min(W, H)));
    const len = full * Math.min(1.15, pullFrac * 1.1);
    const ang = ((30 + ((k * 7) % 21)) * Math.PI) / 180;
    const tx = b.cx - len * Math.cos(ang);
    const ty = b.cy + len * Math.sin(ang);
    await down(b.cx, b.cy);
    await sleep(page, 60);
    for (let i = 1; i <= 10; i++) {
      await move(b.cx + ((tx - b.cx) * i) / 10, b.cy + ((ty - b.cy) * i) / 10);
      await sleep(page, 30);
    }
    if (!slingShot) {
      slingShot = true;
      await shot("1b_sling_pull");
    }
    await sleep(page, 120);
    await up(tx, ty);
    return true;
  }

  async function holdFor(ms) {
    const x = W * 0.5;
    const y = H * 0.55;
    await down(x, y);
    await sleep(page, ms);
    await up(x, y);
  }

  // ---- G6 defaults (fresh page) -------------------------------------------------------------
  const g6 = {};
  {
    const s = await rs();
    g6.default_off = s.experimental === false && s.view === "room";
    g6.view_button_hidden = await page.evaluate(() => document.getElementById("btn-range-view").hidden);
  }

  // ---- G5 sandbox: the room camera does not move by itself during 60 s of play -----------------
  const sandbox = { seconds: SANDBOX_S };
  {
    const cam0 = await page.evaluate(() => window.__squishy.getCameraState());
    const tEnd = Date.now() + SANDBOX_S * 1000;
    let flings = 0;
    while (Date.now() < tEnd) {
      await fling(flings++);
      await sleep(page, 2500);
    }
    const cam1 = await page.evaluate(() => window.__squishy.getCameraState());
    const d = (a, b) => Math.max(...a.map((v, i) => Math.abs(v - b[i])));
    sandbox.flings = flings;
    sandbox.pos_change_m = d(cam0.pos, cam1.pos);
    sandbox.target_change_m = d(cam0.target, cam1.target);
    sandbox.fov_change_deg = Math.abs(cam0.fov - cam1.fov);
    sandbox.pass = sandbox.pos_change_m === 0 && sandbox.target_change_m === 0 && sandbox.fov_change_deg === 0;
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset" }));
    await sleep(page, 800);
  }

  // ---- Enter the Range -----------------------------------------------------------------------
  await tapEl("#btn-range");
  await waitPhase(["room"], 5000);
  await sleep(page, 600);
  await shot("1_range_room");
  mark("range_on");

  /**
   * The visible text over the play space during a flight: elements with their own text whose
   * centre is in the middle of the screen (20..80 % across, 22..78 % down). The fixed HUD places
   * are at the edges. Returns a list of short descriptions (empty = pass).
   */
  async function textOverPlay() {
    return page.evaluate(() => {
      const W = window.innerWidth;
      const H = window.innerHeight;
      const out = [];
      for (const e of document.body.querySelectorAll("*")) {
        if (e.closest("canvas, svg, script, style")) continue;
        let own = "";
        for (const n of e.childNodes) if (n.nodeType === 3) own += n.textContent;
        if (!own.trim()) continue;
        if (e.checkVisibility && !e.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
        const r = e.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) continue;
        const cx = r.left + r.width / 2;
        const cy = r.top + r.height / 2;
        if (cx > 0.2 * W && cx < 0.8 * W && cy > 0.22 * H && cy < 0.78 * H) {
          out.push(`${e.tagName.toLowerCase()}${e.id ? "#" + e.id : ""}${e.className && typeof e.className === "string" ? "." + e.className.split(/\s+/)[0] : ""}: ${own.trim().slice(0, 40)}`);
        }
      }
      return out;
    });
  }

  // ---- G1 + G5 + G7: the loops --------------------------------------------------------------
  const frameTimes = [];
  let pass = 0;
  let loopsSkipped = 0;
  for (let k = 0; k < LOOPS; k++) {
    // keep time for the build, the settings, the views and the leave
    if (left() < (VIEWS ? 75 : 25)) {
      loopsSkipped = LOOPS - k;
      console.log(`${TAG}: time budget: ${loopsSkipped} loops not run`);
      break;
    }
    const loop = { k, attempts: 0 };
    let s = await rs();
    let started = false;
    await page.evaluate(() => window.__squishyRange.startSampling());
    await page.evaluate(() => {
      window.__rgFrames = [];
      const f = (t) => {
        window.__rgFrames.push(t);
        if (window.__rgFrames.length < 20000) window.__rgRaf = requestAnimationFrame(f);
      };
      window.__rgRaf = requestAnimationFrame(f);
    });
    for (let a = 0; a < 4 && !started; a++) {
      loop.attempts++;
      if (k === 0 && a === 0) mark("first_launch");
      await sling(k + a);
      s = await waitPhase(["flight"], 2500);
      started = s.phase === "flight";
      if (!started) {
        // Boop stayed in the room: wait until it is still, then try again
        await sleep(page, 1500);
      }
    }
    loop.started = started;
    if (started) {
      if (k === 0) await shot("2_flight_tuck");
      // hold = spread at the top of the arc, let go = tuck before the landing
      await sleep(page, 150);
      const holdMs = 400 + (k % 4) * 200;
      if (k === 0 && SHOTS) {
        const x = W * 0.5;
        const y = H * 0.55;
        await down(x, y);
        await sleep(page, 250);
        await shot("3_flight_spread_hold");
        await sleep(page, holdMs);
        await up(x, y);
      } else {
        await holdFor(holdMs);
      }
      loop.hold_ms = holdMs;
      // docs/MVP.md, Done 4: no text node over the play space in play
      loop.text_over_play = await textOverPlay();
      const sEnd = await waitPhase(["tally"], 45000);
      loop.tally = sEnd.phase === "tally";
      if (k === 0) mark("first_tally");
      await sleep(page, 900);
      const st = await rs();
      loop.tally_visible = st.tallyVisible;
      loop.measures = st.lastRun ? st.lastRun.measures : null;
      if (k === 0) await shot("4_tally");
      loop.samples = await page.evaluate(() => window.__squishyRange.stopSampling());
      // Again
      const tA = Date.now();
      const okAgain = await tapEl("#btn-range-again");
      const back = await waitPhase(["room"], 3000);
      loop.again_ms = Date.now() - tA;
      loop.again_ok = okAgain && back.phase === "room";
      const st2 = await rs();
      loop.again_hook_ms = st2.againMs.length ? st2.againMs[st2.againMs.length - 1] : null;
      loop.pass = loop.tally && loop.tally_visible && loop.again_ok && loop.measures != null && loop.text_over_play.length === 0;
    } else {
      loop.samples = await page.evaluate(() => window.__squishyRange.stopSampling());
      loop.pass = false;
    }
    const ft = await page.evaluate(() => {
      cancelAnimationFrame(window.__rgRaf);
      return window.__rgFrames.slice();
    });
    for (let i = 1; i < ft.length; i++) frameTimes.push(ft[i] - ft[i - 1]);
    if (loop.pass) pass++;
    rep.loops.push(loop);
    console.log(
      `${TAG} loop ${k + 1}/${LOOPS}: ${loop.pass ? "pass" : "FAIL"} attempts ${loop.attempts} distance ${loop.measures ? loop.measures.distance_m : "-"} again ${loop.again_ms} ms` +
        ` text over play ${loop.text_over_play ? loop.text_over_play.length : "-"}${loop.text_over_play && loop.text_over_play.length ? " " + JSON.stringify(loop.text_over_play.slice(0, 4)) : ""}`,
    );
    await sleep(page, 700);
  }

  // ---- Build: place a fan and a bouncer, see them, take one away -----------------------------
  const build = {};
  {
    await tapEl("#btn-range-build");
    await sleep(page, 400);
    await tapEl("#btn-range-fan");
    await sleep(page, 200);
    // drag to look along the range, then tap the ground
    await down(W * 0.8, H * 0.6);
    for (let i = 1; i <= 8; i++) {
      await move(W * 0.8 - (W * 0.5 * i) / 8, H * 0.6);
      await sleep(page, 25);
    }
    await up(W * 0.3, H * 0.6);
    await sleep(page, 300);
    const before = (await rs()).objects.length;
    await tap(W * 0.6, H * 0.62);
    await sleep(page, 500);
    await tapEl("#btn-range-bouncer");
    await tap(W * 0.35, H * 0.62);
    await sleep(page, 600);
    const after = await rs();
    build.placed = after.objects.length - before;
    await shot("5_build");
    await tapEl("#btn-range-done");
    await sleep(page, 400);
    build.done = (await rs()).build === null;
  }

  // ---- Settings group and G6 lock -------------------------------------------------------------
  {
    await page.evaluate(() => window.__squishy.setSettingsVisible(true));
    await sleep(page, 300);
    await page.evaluate(() => document.getElementById("settings-experimental-views")?.scrollIntoView());
    await sleep(page, 200);
    await shot("6_settings_experimental");
    await page.evaluate(() => window.__squishy.setFeelSettings({ reducedMotion: true }));
    await sleep(page, 200);
    await page.evaluate(() => window.__squishyRange.setExperimental(true));
    await sleep(page, 200);
    const sLock = await rs();
    g6.reduced_motion_locks = sLock.experimentalAllowed === false && sLock.view === "side";
    g6.checkbox_disabled = await page.evaluate(() => document.getElementById("set-exp-views").disabled);
    await page.evaluate(() => window.__squishy.setFeelSettings({ reducedMotion: false }));
    await page.evaluate(() => window.__squishy.setSettingsVisible(false));
    await sleep(page, 200);
  }

  // ---- G6: Behind and Eyes, one run each ---------------------------------------------------
  const views = {};
  if (VIEWS) {
    await page.evaluate(() => window.__squishyRange.setExperimental(true));
    await sleep(page, 200);
    for (const want of ["behind", "eyes"]) {
      let v = (await rs()).view;
      for (let i = 0; i < 3 && v !== want; i++) {
        await tapEl("#btn-range-view");
        await sleep(page, 150);
        v = (await rs()).view;
      }
      await page.evaluate(() => window.__squishyRange.startSampling());
      let started = false;
      for (let a = 0; a < 3 && !started; a++) {
        await sling(a);
        started = (await waitPhase(["flight"], 2500)).phase === "flight";
      }
      await sleep(page, 400);
      await shot(`7_view_${want}`);
      await waitPhase(["tally"], 30000);
      const samples = await page.evaluate(() => window.__squishyRange.stopSampling());
      views[want] = analyseChase(samples.filter((x) => x.view === want));
      await tapEl("#btn-range-again");
      await waitPhase(["room"], 3000);
      await sleep(page, 500);
    }
    await page.evaluate(() => window.__squishyRange.setExperimental(false));
  }

  // ---- Leave ----------------------------------------------------------------------------------
  await tapEl("#btn-range");
  const off = await waitPhase(["off"], 5000);
  const leave_ok = off.phase === "off";
  await sleep(page, 400);
  await shot("8_left_range");

  rep.app_errors = await page.evaluate(() => window.__squishy.consoleErrors || []);
  const video = VIDEO ? page.video() : null;
  await ctx.close();
  await browser.close();
  if (staticSrv) staticSrv.server.close();
  if (video) {
    const src = await video.path();
    const dst = path.join(OUT, `range_${TAG}.webm`);
    fs.renameSync(src, dst);
    rep.video = path.basename(dst);
  }

  // ---- Analysis ----------------------------------------------------------------------------------
  const g5 = analyseSide(rep.loops);
  frameTimes.sort((a, b) => a - b);
  const pct = (p) => frameTimes[Math.min(frameTimes.length - 1, Math.floor(p * frameTimes.length))] || NaN;
  const g7 = {
    frames: frameTimes.length,
    median_ms: pct(0.5),
    p95_ms: pct(0.95),
    fps_median: 1000 / pct(0.5),
    fps_p5: 1000 / pct(0.95),
  };
  g7.pass_60fps = g7.fps_median >= 58;
  const errors = rep.console_errors.length + (rep.app_errors || []).length;
  const g1 = { loops: LOOPS, passed: pass, not_run: loopsSkipped, console_errors: errors, pass: pass === LOOPS && errors === 0 };
  const out = {
    size: TAG,
    g1,
    g5,
    g5_sandbox: sandbox,
    g6: { ...g6, views, pass: g6.default_off && g6.view_button_hidden && g6.reduced_motion_locks && Object.values(views).every((v) => v.pass) },
    g7,
    build,
    leave_ok,
    marks: rep.marks,
    shots: rep.shots,
    video: rep.video || null,
    console_errors: rep.console_errors.slice(0, 20),
    app_errors: (rep.app_errors || []).slice(0, 20),
    loops: rep.loops.map((l) => ({ ...l, samples: undefined, n_samples: l.samples ? l.samples.length : 0 })),
  };
  fs.writeFileSync(path.join(OUT, `range_run_${TAG}.json`), JSON.stringify(out, null, 1));
  clearTimeout(hard);
  console.log(JSON.stringify({ size: TAG, g1, g5: { ...g5, runs: undefined }, g5_sandbox: sandbox, g6: out.g6, g7, build, leave_ok }, null, 1));
}

/** G5 on the side scroll: the frames of each run from the launch to the tally. */
function analyseSide(loops) {
  const runs = [];
  let frames = 0;
  let framed = 0;
  let worst = { a_state: 0, j_state: 0, a_frames: 0, j_frames: 0, roll_deg: 0, pitch_change_deg: 0, fov_change_deg: 0, sign_flips_05s: 0 };
  for (const l of loops) {
    const smp = (l.samples || []).filter((x) => x.on && x.view === "side" && !x.build && (x.phase === "flight" || x.phase === "tally"));
    if (smp.length < 3) continue;
    const pitch0 = smp[0].pitch;
    const fov0 = smp[0].fov;
    let lastFlipT = -1e9;
    let lastSign = 0;
    let run = { n: smp.length, framed: 0 };
    for (let i = 0; i < smp.length; i++) {
      const s = smp[i];
      worst.roll_deg = Math.max(worst.roll_deg, Math.abs((s.roll * 180) / Math.PI));
      worst.pitch_change_deg = Math.max(worst.pitch_change_deg, Math.abs(((s.pitch - pitch0) * 180) / Math.PI));
      worst.fov_change_deg = Math.max(worst.fov_change_deg, Math.abs(s.fov - fov0));
      if (s.side) {
        worst.a_state = Math.max(worst.a_state, Math.hypot(s.side.ax || 0, s.side.ay || 0));
        if (i > 0 && smp[i - 1].side) {
          const dt = s.t - smp[i - 1].t;
          if (dt > 1e-4) worst.j_state = Math.max(worst.j_state, Math.hypot((s.side.ax || 0) - (smp[i - 1].side.ax || 0), (s.side.ay || 0) - (smp[i - 1].side.ay || 0)) / Math.min(dt, 0.05));
        }
        const sg = Math.abs(s.side.vx) < 1e-6 ? 0 : Math.sign(s.side.vx);
        if (sg !== 0) {
          if (lastSign !== 0 && sg !== lastSign) {
            if (s.t - lastFlipT < 0.5) worst.sign_flips_05s++;
            lastFlipT = s.t;
          }
          lastSign = sg;
        }
      }
      if (i >= 2) {
        const a = smp[i - 2];
        const b = smp[i - 1];
        const dt1 = b.t - a.t;
        const dt2 = s.t - b.t;
        if (dt1 > 1e-3 && dt2 > 1e-3) {
          const v1 = [(b.x - a.x) / dt1, (b.y - a.y) / dt1];
          const v2 = [(s.x - b.x) / dt2, (s.y - b.y) / dt2];
          const acc = Math.hypot(v2[0] - v1[0], v2[1] - v1[1]) / ((dt1 + dt2) / 2);
          worst.a_frames = Math.max(worst.a_frames, acc);
        }
      }
      frames++;
      if (s.boopX >= 0.2 && s.boopX <= 0.8) {
        framed++;
        run.framed++;
      }
    }
    run.framed_share = run.framed / run.n;
    runs.push(run);
  }
  const share = framed / Math.max(1, frames);
  return {
    runs_measured: runs.length,
    frames,
    boop_in_middle_60_share: share,
    ...worst,
    pass_orientation: worst.roll_deg < 0.01 && worst.pitch_change_deg < 0.01 && worst.fov_change_deg < 1e-6,
    pass_motion: worst.a_state <= 6.0 + 1e-6 && worst.j_state <= 30.0 + 1e-3 && worst.sign_flips_05s === 0,
    pass_framing: share >= 0.99,
    runs,
  };
}

/** G6 on a chase view: roll (horizon) and the turn speed of the view direction. */
function analyseChase(smp) {
  let roll = 0;
  let turn = 0;
  const turns = [];
  for (let i = 0; i < smp.length; i++) {
    roll = Math.max(roll, Math.abs((smp[i].roll * 180) / Math.PI));
    if (i > 0) {
      const a = smp[i - 1].fwd;
      const b = smp[i].fwd;
      const dt = smp[i].t - smp[i - 1].t;
      if (dt > 1e-3) {
        const dot = Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]));
        const w = (Math.acos(dot) * 180) / Math.PI / Math.max(dt, 1 / 60);
        turns.push(w);
        turn = Math.max(turn, w);
      }
    }
  }
  turns.sort((x, y) => x - y);
  return {
    frames: smp.length,
    max_roll_deg: roll,
    max_turn_deg_s: turn,
    p99_turn_deg_s: turns.length ? turns[Math.floor(turns.length * 0.99)] : 0,
    pass: smp.length > 10 && roll <= 1.0 && turn <= 90.0 * 1.02,
  };
}

/**
 * --sizes A,B and --video-sizes C,D: one child run per size (gates, then short video runs of one loop).
 * The Mac job tool runs one command with no shell, so this script runs the plan itself.
 */
function runPlan() {
  const { spawnSync } = require("child_process");
  const base = [];
  for (const k of ["--dir", "--url", "--loops", "--sandbox-s", "--budget-s"]) {
    const v = arg(k, null);
    if (v != null) base.push(k, v);
  }
  if (has("--cpu")) base.push("--cpu");
  let rc = 0;
  for (const sz of (arg("--sizes", "") || "").split(",").filter(Boolean)) {
    const r = spawnSync(process.execPath, [__filename, ...base, "--size", sz, "--out", path.join(OUT, "gates"), "--shots"], { stdio: "inherit" });
    rc = rc || r.status || 0;
  }
  for (const sz of (arg("--video-sizes", "") || "").split(",").filter(Boolean)) {
    const r = spawnSync(
      process.execPath,
      [__filename, ...(arg("--dir", null) ? ["--dir", arg("--dir", null)] : ["--url", arg("--url", null)]), ...(has("--cpu") ? ["--cpu"] : []),
        "--size", sz, "--out", path.join(OUT, "video"), "--loops", "1", "--sandbox-s", "0", "--no-views", "--video",
        "--budget-s", arg("--budget-s", "200")],
      { stdio: "inherit" }
    );
    rc = rc || r.status || 0;
  }
  process.exit(rc);
}

if (arg("--sizes", null) || arg("--video-sizes", null)) {
  runPlan();
} else {
  main().catch((e) => {
    console.error(e);
    process.exit(1);
  });
}
