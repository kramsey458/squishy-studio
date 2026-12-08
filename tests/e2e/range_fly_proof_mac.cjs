"use strict";
/**
 * Real-Metal-GPU (1920x1080) & Real-Pyodide proof suite for Step 1b (`fly`).
 * Runs on Mac lab `m6` via `scripts/mac_job.py`:
 *   node tests/e2e/range_fly_proof_mac.cjs OUT_DIR PYTHON
 *
 * Produces in OUT_DIR:
 * - node_tests.txt (result of `node --test tests/e2e/*.mjs`)
 * - 6 stills (1920x1080) of Brick Viaduct: viaduct_01_pull.png .. viaduct_06_stop.png
 * - 1 full clear clip of Brick Viaduct: viaduct_clear.mp4 (or .webm if ffmpeg absent)
 * - 4 stills (1920x1080) of Open Field: field_01_launch.png .. field_04_far_run.png
 * - 1 full long run clip of Open Field: field_run.mp4
 * - Real Pyodide web preview (dist/preview) flight tick cost & determinism-after-Again check
 * - fly_gpu_report.json
 */

const { chromium } = require("playwright");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const OUT_DIR = path.resolve(process.argv[2] || "out");
const PY = process.argv[3] || "python";

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json",
  ".py": "text/plain; charset=utf-8",
  ".npz": "application/octet-stream",
  ".bin": "application/octet-stream",
  ".wasm": "application/wasm",
  ".png": "image/png",
  ".svg": "image/svg+xml",
};

function checkPlaySpaceText() {
  const W = innerWidth, H = innerHeight;
  const tops = [document.querySelector("header.hud-top"), document.querySelector(".rg-strip"), document.querySelector(".rg-band")]
    .filter((e) => e && e.getClientRects().length)
    .map((e) => e.getBoundingClientRect().bottom);
  const top = tops.length ? Math.max(...tops) : 0;
  const hidden = (el) => {
    for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.display === "none" || cs.visibility === "hidden" || Number(cs.opacity) === 0) return true;
      if (e.hidden) return true;
    }
    return false;
  };
  const out = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const t = walker.currentNode;
    const text = t.textContent.trim();
    if (!text) continue;
    const el = t.parentElement;
    if (!el || el.closest("script,style,noscript,title")) continue;
    if (hidden(el)) continue;
    const r = document.createRange();
    r.selectNodeContents(t);
    for (const b of r.getClientRects()) {
      if (b.width < 1 || b.height < 1) continue;
      if (b.bottom > top + 1 && b.top < H && b.right > 0 && b.left < W) {
        out.push({ text: text.slice(0, 40), id: el.id || "", cls: String(el.className || ""), rect: [b.left, b.top, b.right, b.bottom].map(Math.round) });
        break;
      }
    }
  }
  return { top: Math.round(top), out, phase: window.__squishyRange.getState().phase };
}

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
  const pidPath = path.join(OUT_DIR, "range_server.json");
  try {
    fs.unlinkSync(pidPath);
  } catch {
    // none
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
    if (proc.exitCode !== null) throw new Error(`server exited (${proc.exitCode}): ${logs.slice(-2000)}`);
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
        // wait
      }
    }
    await sleep(150);
  }
  proc.kill("SIGTERM");
  throw new Error(`server did not start: ${logs.slice(-2000)}`);
}

function startStaticServer(rootDir, prefix = "/squishy-studio/") {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const clean = (req.url || "/").split("?")[0].split("#")[0];
      if (!clean.startsWith(prefix)) {
        res.writeHead(404);
        res.end("not found");
        return;
      }
      let rel = clean.slice(prefix.length) || "index.html";
      if (rel.endsWith("/")) rel += "index.html";
      const fp = path.join(rootDir, rel);
      if (!fp.startsWith(rootDir) || !fs.existsSync(fp) || fs.statSync(fp).isDirectory()) {
        res.writeHead(404);
        res.end("missing");
        return;
      }
      const ext = path.extname(fp).toLowerCase();
      res.writeHead(200, { "Content-Type": MIME[ext] || "application/octet-stream" });
      fs.createReadStream(fp).pipe(res);
    });
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      resolve({ srv, url: `http://127.0.0.1:${port}${prefix}` });
    });
  });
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

async function waitFor(page, fn, ms = 30000) {
  await page.waitForFunction(fn, null, { timeout: ms, polling: 50 });
}

function saveVideoAsMp4(webmPath, mp4Path) {
  if (!webmPath || !fs.existsSync(webmPath)) return { ok: false, path: "" };
  const ff = spawnSync("ffmpeg", ["-y", "-i", webmPath, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "22", "-preset", "veryfast", mp4Path], {
    encoding: "utf8",
  });
  if (ff.status === 0 && fs.existsSync(mp4Path)) {
    try {
      fs.unlinkSync(webmPath);
    } catch {
      // keep
    }
    return { ok: true, path: mp4Path, bytes: fs.statSync(mp4Path).size };
  }
  const fallback = mp4Path.replace(/\.mp4$/, ".webm");
  fs.copyFileSync(webmPath, fallback);
  return { ok: true, path: fallback, bytes: fs.statSync(fallback).size, note: "ffmpeg unavailable, kept webm" };
}

function cameraSummary(samples) {
  const flight = (samples || []).filter((s) => s.phase === "flight");
  if (!flight.length) return { n: 0, ok: false };
  const maxRoll = Math.max(...flight.map((s) => Math.abs(s.roll || 0)));
  const fovs = flight.map((s) => s.fov);
  const zs = flight.map((s) => s.z);
  const fovSpan = Math.max(...fovs) - Math.min(...fovs);
  const zSpan = Math.max(...zs) - Math.min(...zs);
  return {
    n: flight.length,
    max_abs_roll: +maxRoll.toFixed(6),
    fov_span: +fovSpan.toFixed(4),
    z_span_m: +zSpan.toFixed(4),
    ok: maxRoll < 1e-3 && fovSpan < 1e-3 && zSpan < 0.05,
  };
}

/** Real mouse drag from Boop/launcher back along angleDeg at pull (0..1), optional mid-drag hook before release. */
async function dragLaunch(page, pull, angleDeg, beforeRelease = null) {
  const pts = await page.evaluate(() => window.__squishyRange.screenPoints());
  const x0 = pts.launcher?.x ?? pts.boop.x;
  const y0 = pts.launcher?.y ?? pts.boop.y;
  const dragPx = Number(pts.dragPx) || Number(pts.fullPx) || 260;
  const rad = (angleDeg * Math.PI) / 180;
  const dx = -pull * dragPx * Math.cos(rad);
  const dy = pull * dragPx * Math.sin(rad); // screen +y is down
  await page.mouse.move(x0, y0);
  await page.mouse.down();
  const steps = 18;
  for (let k = 1; k <= steps; k++) {
    await page.mouse.move(x0 + (dx * k) / steps, y0 + (dy * k) / steps);
    await sleep(18);
  }
  await sleep(200);
  const aim = await page.evaluate(() => window.__squishyRange.getState().aim);
  console.log("  dragLaunch:", JSON.stringify({ x0: Math.round(x0), y0: Math.round(y0), dragPx: Math.round(dragPx), aim }));
  if (beforeRelease) await beforeRelease();
  await page.mouse.up();
}

function runNodeTests() {
  const files = fs
    .readdirSync(path.join(process.cwd(), "tests", "e2e"))
    .filter((f) => f.endsWith(".mjs"))
    .sort()
    .map((f) => path.join("tests", "e2e", f));
  const res = spawnSync(process.execPath, ["--test", ...files], { encoding: "utf8" });
  const text = (res.stdout || "") + "\n" + (res.stderr || "");
  fs.writeFileSync(path.join(OUT_DIR, "node_tests.txt"), text, "utf8");
  return { exit_code: res.status, files, tail: text.trim().split(/\r?\n/).slice(-12) };
}

async function runViaductCapture(browser, port) {
  const vidDir = path.join(OUT_DIR, "vid_viaduct");
  fs.mkdirSync(vidDir, { recursive: true });
  const ctx = await browser.newContext({
    viewport: { width: 1920, height: 1080 },
    recordVideo: { dir: vidDir, size: { width: 1920, height: 1080 } },
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));

  await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: "domcontentloaded" });
  await waitFor(page, () => window.__squishy && window.__squishy.connectionState === "ready", 30000);
  await waitFor(page, () => window.__squishyRange && document.getElementById("btn-range"), 10000);
  const renderer = await page.evaluate(() => window.__squishy.renderer);

  // Enter through the play room
  await page.click("#btn-range");
  await waitFor(page, () => window.__squishyRange.getState().on === true, 10000);
  await page.click("#btn-range-stages");
  await waitFor(page, () => !!document.getElementById("btn-range-course-viaduct"), 5000);
  await page.click("#btn-range-course-viaduct");
  await waitFor(
    page,
    () => {
      const s = window.__squishyRange.getState();
      return s.course === "viaduct" && s.phase === "room" && s.intro === "done";
    },
    15000
  );
  await sleep(300);

  const roomUi = await page.evaluate(() => ({
    loadoutVisible: !document.getElementById("range-free-loadout")?.hidden,
    moneyHidden: Boolean(document.getElementById("range-money")?.hidden),
    mapVisible: !document.querySelector(".rg-map-wrap")?.hidden,
  }));
  const roomText = await page.evaluate(checkPlaySpaceText);

  await page.evaluate(() => window.__squishyRange.startSampling());

  // Real pointer drag for Brick Viaduct clear (Cannon T3, pull=0.85, angle=24 deg)
  const stills = {};
  await dragLaunch(page, 0.85, 24.0, async () => {
    const p1 = path.join(OUT_DIR, "viaduct_01_pull.png");
    await page.screenshot({ path: p1 });
    stills.pull = p1;
  });

  await waitFor(page, () => window.__squishyRange.getState().phase === "flight", 5000);
  let holding = false;
  let flightText = null;
  let flightLoadoutHidden = false;
  const tStart = Date.now();

  while (Date.now() - tStart < 25000) {
    const st = await page.evaluate(() => window.__squishyRange.getState());
    const d = Number(st.distM) || 0;
    const broke = Number(st.breaks) > 0;

    if (st.phase !== "flight") break;

    if (!stills.climb && d >= 18) {
      const p2 = path.join(OUT_DIR, "viaduct_02_climb.png");
      await page.screenshot({ path: p2 });
      stills.climb = p2;
      flightLoadoutHidden = await page.evaluate(() => Boolean(document.getElementById("range-free-loadout")?.hidden));
      flightText = await page.evaluate(checkPlaySpaceText);
    }

    // Hold Space from apex through updraft fan (d in [34, 90]) and flare after break
    const wantHold = (d >= 34 && d < 90 && !broke) || broke;
    if (wantHold !== holding) {
      if (wantHold) await page.keyboard.down("Space");
      else await page.keyboard.up("Space");
      holding = wantHold;
    }

    if (!stills.fan && d >= 59 && holding) {
      const p3 = path.join(OUT_DIR, "viaduct_03_fan_glide.png");
      await page.screenshot({ path: p3 });
      stills.fan = p3;
    }
    if (!stills.dive && d >= 102 && !holding && !broke) {
      const p4 = path.join(OUT_DIR, "viaduct_04_dive.png");
      await page.screenshot({ path: p4 });
      stills.dive = p4;
    }
    if (!stills.hit && (broke || d >= 119.0)) {
      const p5 = path.join(OUT_DIR, "viaduct_05_hit.png");
      await page.screenshot({ path: p5 });
      stills.hit = p5;
    }
    await sleep(25);
  }
  if (holding) {
    await page.keyboard.up("Space");
    holding = false;
  }

  await waitFor(page, () => window.__squishyRange.getState().phase === "tally", 12000);
  await sleep(450);
  const p6 = path.join(OUT_DIR, "viaduct_06_stop.png");
  await page.screenshot({ path: p6 });
  stills.stop = p6;

  const finalState = await page.evaluate(() => window.__squishyRange.getState());
  const samples = await page.evaluate(() => window.__squishyRange.stopSampling());
  const camCheck = cameraSummary(samples);

  // Verify one-key R retry from tally AND mid-flight
  await page.keyboard.press("KeyR");
  await waitFor(page, () => window.__squishyRange.getState().phase === "room", 5000);
  await page.evaluate(() => window.__squishyRange.launch(0.85, 24.0));
  await waitFor(
    page,
    () => window.__squishyRange.getState().phase === "flight" && window.__squishyRange.getState().distM > 14,
    5000
  );
  await page.keyboard.press("KeyR");
  await waitFor(page, () => window.__squishyRange.getState().phase === "room", 5000);
  const midFlightRWorks = (await page.evaluate(() => window.__squishyRange.getState())).phase === "room";

  // Return to play room so next capture enters fresh through #btn-range
  await page.click("#btn-range-back");
  await waitFor(page, () => window.__squishyRange.getState().on === false, 5000);

  const videoPath = await page.video().path();
  await ctx.close();
  const clip = saveVideoAsMp4(videoPath, path.join(OUT_DIR, "viaduct_clear.mp4"));

  return {
    renderer,
    errors,
    roomUi,
    flightLoadoutHidden,
    roomTextViolations: roomText.out,
    flightTextViolations: flightText ? flightText.out : [],
    camCheck,
    midFlightRWorks,
    result: finalState.lastRun?.result || "",
    measures: finalState.lastRun?.measures || {},
    goals: finalState.lastRun?.goals || [],
    stills,
    clip,
    ok:
      errors.length === 0 &&
      finalState.lastRun?.result === "clear" &&
      roomUi.loadoutVisible &&
      roomUi.moneyHidden &&
      flightLoadoutHidden &&
      roomText.out.length === 0 &&
      (flightText ? flightText.out.length === 0 : true) &&
      camCheck.ok &&
      midFlightRWorks,
  };
}

async function runFieldCapture(browser, port) {
  const vidDir = path.join(OUT_DIR, "vid_field");
  fs.mkdirSync(vidDir, { recursive: true });
  const ctx = await browser.newContext({
    viewport: { width: 1920, height: 1080 },
    recordVideo: { dir: vidDir, size: { width: 1920, height: 1080 } },
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));

  await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: "domcontentloaded" });
  await waitFor(page, () => window.__squishy && window.__squishy.connectionState === "ready", 30000);
  await waitFor(page, () => window.__squishyRange && document.getElementById("btn-range"), 10000);
  const alreadyOn = await page.evaluate(() => window.__squishyRange.getState().on);
  if (!alreadyOn) await page.click("#btn-range");
  await waitFor(page, () => window.__squishyRange.getState().on === true, 10000);
  // Enter Open Field via its dedicated top-bar button beside Stages
  await page.click("#btn-range-field");
  await waitFor(
    page,
    () => {
      const s = window.__squishyRange.getState();
      return s.course === "field" && s.phase === "room";
    },
    10000
  );
  await sleep(300);

  const stills = {};
  await page.evaluate(() => window.__squishyRange.startSampling());

  // Real pointer drag launch on Open Field
  await dragLaunch(page, 0.85, 26.0, async () => {
    const p1 = path.join(OUT_DIR, "field_01_launch.png");
    await page.screenshot({ path: p1 });
    stills.launch = p1;
  });

  await waitFor(page, () => window.__squishyRange.getState().phase === "flight", 5000);
  let holding = false;
  let prevD = 0;
  let prevY = 5;
  let prevT = Date.now();
  let maxDist = 0;
  let flightText = null;
  const tStart = Date.now();

  while (Date.now() - tStart < 55000) {
    const st = await page.evaluate(() => window.__squishyRange.getState());
    if (st.phase !== "flight") break;
    const now = Date.now();
    const dt = Math.max(0.015, (now - prevT) / 1000);
    const d = Number(st.distM) || 0;
    const y = Number(st.com?.[1]) || 0;
    const vx = (d - prevD) / dt;
    const vy = (y - prevY) / dt;
    prevD = d;
    prevY = y;
    prevT = now;
    if (d > maxDist) maxDist = d;

    // Skilled swoop-chain Space-hold policy matching Open Field layout (80 m sections starting at x=40)
    let wantHold = false;
    const elapsed = (now - tStart) / 1000;
    if (elapsed >= 0.35) {
      if (d < 30) {
        wantHold = elapsed >= 1.5;
      } else {
        const sec = Math.max(0, Math.floor((d - 40) / 80));
        const loc = d - (40 + sec * 80);
        const odd = sec % 2 === 1;
        const fanX = odd ? 2 : 0;
        const targets = odd ? [25.5, 49.0, 66.0] : [25.0, 47.5, 65.0];
        if ((Math.abs(loc - fanX) <= 7.5 || loc >= 72.5) && y < 22.0) {
          wantHold = true;
        } else if (y > 13.5 && vx < 16.5 && vy < 3.0) {
          wantHold = false;
        } else if (y < 8.5 && vy < -4.0 && vx < 20.0) {
          wantHold = true;
        } else if (vy > 3.5) {
          wantHold = false;
        } else {
          let diving = false;
          for (const tx of targets) {
            const dx = tx - loc;
            if (dx >= -1.5 && dx <= 10.0 && y < 7.0 && vy < 1.0) diving = true;
          }
          wantHold = !diving;
        }
      }
    }

    if (wantHold !== holding) {
      if (wantHold) await page.keyboard.down("Space");
      else await page.keyboard.up("Space");
      holding = wantHold;
    }

    if (!stills.fan && d >= 39 && holding) {
      const p2 = path.join(OUT_DIR, "field_02_fan_soar.png");
      await page.screenshot({ path: p2 });
      stills.fan = p2;
      flightText = await page.evaluate(checkPlaySpaceText);
    }
    if (!stills.chain && d >= 145) {
      const p3 = path.join(OUT_DIR, "field_03_pad_chain.png");
      await page.screenshot({ path: p3 });
      stills.chain = p3;
    }
    if (!stills.far && d >= 300) {
      const p4 = path.join(OUT_DIR, "field_04_far_run.png");
      await page.screenshot({ path: p4 });
      stills.far = p4;
    }
    if (d >= 450 && stills.far && !stills.farLow) {
      await page.screenshot({ path: stills.far });
      stills.farLow = true;
    }
    await sleep(30);
  }
  if (holding) {
    await page.keyboard.up("Space");
    holding = false;
  }

  // If still flying at 38s, let it glide down briefly or end cleanly
  const stNow = await page.evaluate(() => window.__squishyRange.getState());
  if (!stills.far) {
    const p4 = path.join(OUT_DIR, "field_04_far_run.png");
    await page.screenshot({ path: p4 });
    stills.far = p4;
  }
  if (!stills.chain) {
    const p3 = path.join(OUT_DIR, "field_03_pad_chain.png");
    await page.screenshot({ path: p3 });
    stills.chain = p3;
  }
  if (stNow.phase === "flight") {
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "range_end" }));
    await waitFor(page, () => window.__squishyRange.getState().phase === "tally", 5000);
  }
  await sleep(400);
  const finalState = await page.evaluate(() => window.__squishyRange.getState());
  const samples = await page.evaluate(() => window.__squishyRange.stopSampling());
  const camCheck = cameraSummary(samples);

  const videoPath = await page.video().path();
  await ctx.close();
  const clip = saveVideoAsMp4(videoPath, path.join(OUT_DIR, "field_run.mp4"));

  return {
    errors,
    maxDistM: +Math.max(maxDist, Number(finalState.lastRun?.measures?.distance_m) || 0).toFixed(1),
    fieldBestM: Number(finalState.fieldBestM) || 0,
    result: finalState.lastRun?.result || "",
    flightTextViolations: flightText ? flightText.out : [],
    camCheck,
    stills: { launch: stills.launch, fan: stills.fan, chain: stills.chain, far: stills.far },
    clip,
    ok:
      errors.length === 0 &&
      Math.max(maxDist, Number(finalState.lastRun?.measures?.distance_m) || 0) >= 250 &&
      (flightText ? flightText.out.length === 0 : true) &&
      camCheck.ok,
  };
}

async function runPyodideProof(browser) {
  const prevDir = path.join(process.env.TMPDIR || "/tmp", "fly_preview_dist");
  const build = spawnSync(PY, ["scripts/build_preview.py", "--out", prevDir], { encoding: "utf8" });
  if (build.status !== 0) {
    return { ok: false, error: `build_preview failed: ${(build.stderr || build.stdout || "").slice(-1000)}` };
  }
  const { srv, url } = await startStaticServer(prevDir, "/squishy-studio/");
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));

  try {
    const t0 = Date.now();
    await page.goto(url, { waitUntil: "load" });
    await waitFor(page, () => window.__squishy && window.__squishy.connectionState === "ready", 240000);
    const readyS = +((Date.now() - t0) / 1000).toFixed(2);

    await page.click("#btn-range");
    await waitFor(page, () => window.__squishyRange.getState().on === true, 15000);
    await page.click("#btn-range-stages");
    await waitFor(page, () => !!document.getElementById("btn-range-course-viaduct"), 5000);
    await page.click("#btn-range-course-viaduct");
    await waitFor(
      page,
      () => {
        const s = window.__squishyRange.getState();
        return s.course === "viaduct" && s.phase === "room";
      },
      15000
    );

    // 1. Measure real Pyodide worker tick cost during active glide flight on Brick Viaduct
    const perfIdx0 = await page.evaluate(() => (window.__squishyPreview?.perfHistory || []).length);
    await page.evaluate(() => window.__squishyRange.launch(0.85, 24.0));
    await waitFor(page, () => window.__squishyRange.getState().phase === "flight", 10000);
    let holding = false;
    const tf0 = Date.now();
    while (Date.now() - tf0 < 45000) {
      const st = await page.evaluate(() => window.__squishyRange.getState());
      if (st.phase !== "flight") break;
      const d = Number(st.distM) || 0;
      const want = d >= 34 && d < 90;
      if (want !== holding) {
        if (want) await page.keyboard.down("Space");
        else await page.keyboard.up("Space");
        holding = want;
      }
      await sleep(30);
    }
    if (holding) await page.keyboard.up("Space");
    await waitFor(page, () => window.__squishyRange.getState().phase === "tally", 15000);
    const flightPerf = await page.evaluate((i0) => (window.__squishyPreview?.perfHistory || []).slice(i0), perfIdx0);

    const mean = (arr) => (arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0);
    const tickStats = flightPerf.length
      ? {
          windows: flightPerf.length,
          tick_ms_mean: +mean(flightPerf.map((w) => w.tick_ms_mean)).toFixed(2),
          tick_ms_p50: +mean(flightPerf.map((w) => w.tick_ms_p50)).toFixed(2),
          tick_ms_p95: +Math.max(...flightPerf.map((w) => w.tick_ms_p95)).toFixed(2),
          py_tick_ms_mean: +mean(flightPerf.map((w) => w.py_tick_ms_mean)).toFixed(2),
          ticks_per_s: +mean(flightPerf.map((w) => w.ticks_per_s)).toFixed(1),
          realtime_ratio: +mean(flightPerf.map((w) => w.realtime_ratio)).toFixed(2),
        }
      : { windows: 0 };

    // 2. Determinism after Again (R) inside real Pyodide (two identical no-hold shots separated by KeyR)
    await page.keyboard.press("KeyR");
    await waitFor(page, () => window.__squishyRange.getState().phase === "room", 10000);
    await page.evaluate(() => window.__squishyRange.launch(0.85, 24.0));
    await waitFor(page, () => window.__squishyRange.getState().phase === "tally", 45000);
    const run1 = await page.evaluate(() => window.__squishyRange.getState().lastRun);

    await page.keyboard.press("KeyR");
    await waitFor(page, () => window.__squishyRange.getState().phase === "room", 10000);
    await page.evaluate(() => window.__squishyRange.launch(0.85, 24.0));
    await waitFor(page, () => window.__squishyRange.getState().phase === "tally", 45000);
    const run2 = await page.evaluate(() => window.__squishyRange.getState().lastRun);

    const detEqual =
      Boolean(run1 && run2) &&
      run1.result === run2.result &&
      JSON.stringify(run1.measures) === JSON.stringify(run2.measures) &&
      JSON.stringify((run1.goals || []).map((g) => [g.key, g.force_n, g.met])) ===
        JSON.stringify((run2.goals || []).map((g) => [g.key, g.force_n, g.met]));

    await ctx.close();
    srv.close();
    return {
      ready_s: readyS,
      errors,
      flight_tick: tickStats,
      again_determinism_equal: detEqual,
      run1_measures: run1?.measures || null,
      run2_measures: run2?.measures || null,
      ok: errors.length === 0 && tickStats.windows > 0 && detEqual,
    };
  } catch (err) {
    await ctx.close();
    srv.close();
    return { ok: false, errors, error: String(err) };
  }
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const report = { ok: false };

  console.log("=== 1. node --test tests/e2e/*.mjs ===");
  report.node_tests = runNodeTests();
  console.log("node_tests exit:", report.node_tests.exit_code);

  const { proc, port } = await startServer();
  const browser = await launchBrowser();
  try {
    console.log("=== 2. Brick Viaduct 1920x1080 real GPU stills + clip ===");
    report.viaduct = await runViaductCapture(browser, port);
    console.log("viaduct:", JSON.stringify({ ok: report.viaduct.ok, result: report.viaduct.result, renderer: report.viaduct.renderer, cam: report.viaduct.camCheck }));

    console.log("=== 3. Open Field 1920x1080 real GPU stills + clip ===");
    report.field = await runFieldCapture(browser, port);
    console.log("field:", JSON.stringify({ ok: report.field.ok, maxDistM: report.field.maxDistM, best: report.field.fieldBestM, cam: report.field.camCheck }));

    console.log("=== 4. Real Pyodide web preview tick cost & Again determinism ===");
    report.pyodide = await runPyodideProof(browser);
    console.log("pyodide:", JSON.stringify({ ok: report.pyodide.ok, tick: report.pyodide.flight_tick, det: report.pyodide.again_determinism_equal }));
  } finally {
    await browser.close();
    proc.kill("SIGTERM");
  }

  report.ok = Boolean(report.viaduct?.ok && report.field?.ok && report.pyodide?.ok);
  fs.writeFileSync(path.join(OUT_DIR, "fly_gpu_report.json"), JSON.stringify(report, null, 2) + "\n", "utf8");
  console.log("\nGPU+PYODIDE OVERALL:", report.ok ? "PASS" : "CHECK REPORT");
  process.exit(report.ok ? 0 : 1);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
