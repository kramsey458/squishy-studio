"use strict";
/**
 * Real-Metal-GPU (1920x1080) & Real-Pyodide proof suite for branch `fly` (merged with `main`).
 * Runs on Mac lab `m6` via `scripts/mac_job.py`:
 *   node tests/e2e/range_fly_proof_mac.cjs OUT_DIR PYTHON
 *
 * Produces in OUT_DIR (1920x1080 on Metal GPU, entered through Room, non-default material = Rubber):
 * - node_tests.txt (result of `node --test tests/e2e/*.mjs`)
 * - viaduct_00_start.png      (untouched Viaduct start view: Boop + ring + launcher + 62 m fan)
 * - viaduct_01_full_pull.png  (400 px full pull with curved parabolic arrow)
 * - viaduct_02_fan_glide.png  (soaring over 62 m fan with swept wings & rising wind wisps)
 * - viaduct_03_dive.png       (tucked dive over red deck chevrons with air streaks)
 * - viaduct_04_hit.png        (smashing through bricks under concrete cap with debris)
 * - viaduct_05_stop.png       (stopped at backstop with clear run card)
 * - viaduct_clear.mp4         (full Viaduct clear clip)
 * - field_00_start.png        (untouched Field start view: Boop + ring + launcher + 40 m fan)
 * - field_01_pad_chain.png    (chaining bounce pads / golden kickers / skip cushions)
 * - field_02_far_run.png      (far run strictly past 500 m)
 * - field_run.mp4             (full Open Field clip past 500 m)
 * - Real Pyodide web preview (dist/preview) flight tick cost & determinism-after-Again check
 * - fly_gpu_report.json
 */

const { chromium } = require("playwright");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const os = require("os");
const path = require("path");

const OUT_DIR = path.resolve(process.argv[2] || "out");
const PY = process.argv[3] || "python";
const PARAMS_PATH = process.argv[4] ? path.resolve(process.argv[4]) : "";
const PARAMS = (() => {
  const def = {
    preset: 2,
    matBtn: "#btn-range-mat-rubber",
    viaductPull: 0.80,
    viaductAng: 24.0,
    viaductRelD: 82.0,
    fieldPull: 0.82,
    fieldAng: 26.0,
  };
  if (PARAMS_PATH && fs.existsSync(PARAMS_PATH)) {
    try {
      return { ...def, ...JSON.parse(fs.readFileSync(PARAMS_PATH, "utf8")) };
    } catch {
      return def;
    }
  }
  return def;
})();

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

/** His material is in the loadout panel (client/src/range_look/ui.js): open it, pick, close it. */
async function pickMaterial(page) {
  const closed = await page.evaluate(() => Boolean(document.getElementById("range-loadout")?.hidden));
  if (closed) await page.click("#btn-range-loadout");
  await page.click(PARAMS.matBtn);
  await page.click("#btn-range-loadout");
}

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
  if (process.platform === "darwin") {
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
  return chromium.launch({ headless: false, args: ["--ignore-gpu-blocklist"] });
}

async function waitFor(page, fn, ms = 30000, arg = null) {
  await page.waitForFunction(fn, arg, { timeout: ms, polling: 50 });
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

/** Matches tests/e2e/range_page_proof.py camera_check on flight samples. */
function cameraSummary(samples) {
  const flight = (samples || []).filter((s) => s.phase === "flight" && !s.overview);
  if (!flight.length) return { n: 0, ok: false };
  const maxRoll = Math.max(...flight.map((s) => Math.abs(s.roll || 0)));
  const fovs = flight.map((s) => s.fov);
  const zs = flight.map((s) => s.z);
  const fovSpan = Math.max(...fovs) - Math.min(...fovs);
  const zSpan = Math.max(...zs) - Math.min(...zs);
  const accelMax = Math.max(...flight.map((s) => Math.hypot(s.ax || 0, s.ay || 0)));
  let shakes = 0;
  for (const axis of ["x", "y"]) {
    let sign = 0;
    let last = null;
    for (let i = 1; i < flight.length; i++) {
      const a = flight[i - 1];
      const b = flight[i];
      const dt = b.t - a.t;
      if (dt <= 0 || dt > 0.5) continue;
      const v = (b[axis] - a[axis]) / dt;
      if (Math.abs(v) < 0.05) continue;
      const sg = v > 0 ? 1 : -1;
      if (sign && sg !== sign) {
        if (last && b.t - last[0] < 0.4 && Math.abs(a[axis] - last[1]) >= 0.02) shakes++;
        last = [b.t, a[axis]];
      }
      sign = sg;
    }
  }
  return {
    n: flight.length,
    max_abs_roll: +maxRoll.toFixed(6),
    fov_span: +fovSpan.toFixed(4),
    z_span_m: +zSpan.toFixed(5),
    z_m: +zs[0].toFixed(2),
    accel_max: +accelMax.toFixed(1),
    shakes,
    ok: maxRoll < 1e-3 && fovSpan < 1e-3 && zSpan < 1e-3 && shakes === 0 && accelMax <= 600.1,
  };
}

/** Checks start view geometry: start zoom active, Boop + launcher + start target in view under band. */
async function checkStartView(page) {
  return page.evaluate(() => {
    const s = window.__squishyRange.getState();
    const pts = window.__squishyRange.screenPoints();
    const W = innerWidth, H = innerHeight;
    const fr = s.plan?.frame || s.frame;
    const g = s.start?.goal;
    const zoom = Number(s.plan?.zoom || 0);
    const startZoom = Number(s.start?.zoom || 0);
    let gap = null;
    if (g && fr) {
      const x0 = fr.cx - 0.5 * fr.w;
      const x1 = fr.cx + 0.5 * fr.w;
      const y0 = fr.cy - 0.5 * fr.h;
      const y1 = fr.cy + 0.5 * fr.h - (Number(fr.topM) || 0);
      const pm = W / fr.w;
      gap = {
        left: Math.round((g.x0 - x0) * pm),
        right: Math.round((x1 - Math.min(g.x1, g.x0 + 4.0)) * pm),
        bottom: Math.round((g.y0 - y0) * pm),
        top: Math.round((y1 - Math.min(g.y1, g.y0 + 4.0)) * pm),
      };
    }
    const ok =
      Boolean(g && fr) &&
      Math.abs(zoom - startZoom) < 1e-3 &&
      gap.left >= 0 &&
      gap.right >= 0 &&
      gap.bottom >= 0 &&
      gap.top >= 0 &&
      pts.boop.y > s.band &&
      pts.launcher.y > s.band;
    return { ok, zoom: +zoom.toFixed(3), startZoom: +startZoom.toFixed(3), w_m: +(fr?.w || 0).toFixed(1), gap, boop: pts.boop, band: s.band };
  });
}

/** Real mouse wheel zoom toward targetZoom, then Space (goHome) so Boop stays at launcher home. */
async function wheelZoomTo(page, targetZoom) {
  const cur = await page.evaluate(() => window.__squishyRange.getState().plan?.zoom || 1);
  if (Math.abs(cur - targetZoom) < 0.08) return;
  const notches = Math.round(Math.log(targetZoom / cur) / Math.log(1.2));
  const pts = await page.evaluate(() => window.__squishyRange.screenPoints());
  await page.mouse.move(pts.boop.x, pts.boop.y);
  let rem = notches;
  while (rem !== 0) {
    const step = Math.max(-3, Math.min(3, rem));
    await page.mouse.wheel(0, step * 100);
    rem -= step;
    await sleep(60);
  }
  await page.keyboard.press("Space"); // Back to Boop at the player's chosen zoom
  await sleep(700);
}

/** Real mouse drag from Boop back along angleDeg at pull (0..1); optional beforeRelease hook. */
async function dragLaunch(page, pull, angleDeg, opts = {}) {
  const { beforeRelease = null, cancel = false, wheelStepsDuringAim = 0 } = opts;
  const pts = await page.evaluate(() => window.__squishyRange.screenPoints());
  const x0 = pts.boop.x;
  const y0 = pts.boop.y;
  const dragPx = Number(pts.dragPx) || Number(pts.fullPx) || 400;
  const rad = (angleDeg * Math.PI) / 180;
  const dx = -pull * dragPx * Math.cos(rad);
  const dy = pull * dragPx * Math.sin(rad); // screen +y is down
  await page.mouse.move(x0, y0);
  await page.mouse.down();
  const steps = 16;
  for (let k = 1; k <= steps; k++) {
    await page.mouse.move(x0 + (dx * k) / steps, y0 + (dy * k) / steps);
    await sleep(16);
  }
  if (wheelStepsDuringAim !== 0) {
    await page.mouse.wheel(0, wheelStepsDuringAim * 100);
    await sleep(550);
  } else {
    await sleep(320);
  }
  const snap = await page.evaluate(() => {
    const s = window.__squishyRange.getState();
    const ro = document.querySelector(".rg-gauge-readout, #range-gauge-readout");
    return {
      aim: s.aim,
      arrowPts: (s.aimArrow?.pts || []).length,
      zoom: s.plan?.zoom,
      w: s.frame?.w,
      gauge: s.gauge ? { angleDeg: +Number(s.gauge.angleDeg).toFixed(1), pull: +Number(s.gauge.pull).toFixed(3), pinned: Boolean(s.gauge.pinned) } : null,
      readout: ro ? ro.textContent.trim() : "",
    };
  });
  console.log("  dragLaunch:", JSON.stringify({ x0: Math.round(x0), y0: Math.round(y0), dragPx: Math.round(dragPx), ...snap }));
  if (beforeRelease) await beforeRelease(snap);
  if (cancel) {
    await page.keyboard.press("Escape");
    await sleep(80);
  }
  await page.mouse.up();
  return snap;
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
  // A player's courses open by his clears and use his own kit: the test hook opens them with the full kit
  await page.evaluate(() =>
    window.__squishy.sendCommand({ cmd: "range_kit", sling: 3, cannon: 3, helmet: 2, kneepads: 2, chestpad: 2, glide: 2, open: 6 })
  );
  await waitFor(page, () => (window.__squishyRange.getState().coursesOpen || []).length === 2, 10000);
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
  // Pick non-default material (Rubber by default)
  await pickMaterial(page);
  await waitFor(page, (sel) => Boolean(document.querySelector(sel)?.classList.contains("on")), 5000, PARAMS.matBtn);
  await sleep(350);

  const startView = await checkStartView(page);
  const roomText = await page.evaluate(checkPlaySpaceText);
  const roomUi = await page.evaluate((sel) => ({
    loadoutVisible: !document.getElementById("range-free-loadout")?.hidden,
    moneyHidden: Boolean(document.getElementById("range-money")?.hidden),
    mapVisible: !document.querySelector(".rg-map-wrap")?.hidden,
    rubberActive: Boolean(document.querySelector(sel)?.classList.contains("on")),
  }), PARAMS.matBtn);

  const stills = {};
  // 1. Untouched start view of Brick Viaduct (Boop + ring + launcher + 62 m fan + right edge pan tab)
  stills.start = path.join(OUT_DIR, "viaduct_00_start.png");
  await page.screenshot({ path: stills.start });
  const startTabs = await page.evaluate(() => window.__squishyRange.getState().tabs);

  // 1b. Shop on Brick Viaduct: verify Flight gear class (Glide Suit & Long Band) & interactive Wear
  await page.click("#btn-range-shop");
  await waitFor(page, () => window.__squishyRange.getState().shop?.open === true, 5000);
  await sleep(300);
  const shopSnap = await page.evaluate(() => {
    const s = window.__squishyRange.getState();
    const m = s.shop?.model || {};
    const fl = (m.classes || []).find((c) => c.key === "flight");
    return {
      open: Boolean(s.shop?.open),
      freeLoadout: Boolean(m.freeLoadout),
      moneyText: document.getElementById("range-shop-money")?.textContent?.trim() || "",
      classes: (m.classes || []).map((c) => c.title),
      flightKeys: (fl?.items || []).map((i) => i.key),
      glideBefore: s.glide,
    };
  });
  // Wear Paper Wings (tier 1) then Stunt Glider (tier 2) right inside the Shop, scroll Flight gear into crisp view
  await page.click("#shop-wear-glide-1");
  await waitFor(page, () => window.__squishyRange.getState().glide === 1, 5000);
  await page.click("#shop-wear-glide-2");
  await waitFor(page, () => window.__squishyRange.getState().glide === 2, 5000);
  await page.evaluate(() => {
    const fl = document.querySelector('#range-shop [data-class="flight"]');
    if (fl) fl.scrollIntoView({ block: "end" });
  });
  await sleep(250);
  stills.shop = path.join(OUT_DIR, "viaduct_00b_shop.png");
  await page.screenshot({ path: stills.shop });
  await page.keyboard.press("Escape");
  await waitFor(page, () => window.__squishyRange.getState().shop?.open === false, 5000);
  shopSnap.wearWorked = true;

  // 1c. Pan right across Brick Viaduct using real pointer hold on the right edge tab (shows both edge tabs + Back to Boop)
  const vTabBox = await page.locator("#range-pan-right").boundingBox();
  await page.mouse.move(vTabBox.x + vTabBox.width / 2, vTabBox.y + vTabBox.height / 2);
  await page.mouse.down();
  await sleep(1100);
  await page.mouse.up();
  await sleep(350);
  const panSnap = await page.evaluate(() => {
    const s = window.__squishyRange.getState();
    return { away: Boolean(s.plan?.away), cx: +Number(s.frame?.cx || 0).toFixed(1), tabs: s.tabs };
  });
  stills.pan = path.join(OUT_DIR, "viaduct_00c_pan.png");
  await page.screenshot({ path: stills.pan });
  await page.click("#btn-range-home");
  await waitFor(page, () => window.__squishyRange.getState().plan?.away === false, 5000);
  await sleep(250);

  // Player zooms in with wheel to a readable flight scale (~1.8x, w ~18 m), then demonstrates a 400 px full pull with arrow + aim gauge
  await wheelZoomTo(page, 1.85);
  let fullPullSnap = null;
  await dragLaunch(page, 1.0, 24.0, {
    cancel: true,
    beforeRelease: async (snap) => {
      fullPullSnap = snap;
      stills.full_pull = path.join(OUT_DIR, "viaduct_01_full_pull.png");
      await page.screenshot({ path: stills.full_pull });
    },
  });
  await sleep(200);

  // Sample camera from the real clear drag through tally (also testing wheel during aim!)
  await page.evaluate(() => window.__squishyRange.startSampling());
  const launchSnap = await dragLaunch(page, PARAMS.viaductPull, PARAMS.viaductAng, { wheelStepsDuringAim: -1 });
  await waitFor(page, () => window.__squishyRange.getState().phase === "flight", 5000);

  let holding = false;
  let flightText = null;
  let flightLoadoutHidden = false;
  const tStart = Date.now();

  while (Date.now() - tStart < 28000) {
    const st = await page.evaluate(() => window.__squishyRange.getState());
    if (st.phase !== "flight") break;
    const d = Number(st.distM) || 0;
    const broke = Number(st.breaks) > 0;

    if (!flightText && d >= 18) {
      flightLoadoutHidden = await page.evaluate(() => Boolean(document.getElementById("range-free-loadout")?.hidden));
      flightText = await page.evaluate(checkPlaySpaceText);
    }

    // Hold Space from apex through updraft fan and flare after break
    const wantHold = (d >= 34 && d < PARAMS.viaductRelD && !broke) || broke;
    if (wantHold !== holding) {
      if (wantHold) await page.keyboard.down("Space");
      else await page.keyboard.up("Space");
      holding = wantHold;
    }

    if (!stills.fan && d >= 59 && holding) {
      stills.fan = path.join(OUT_DIR, "viaduct_02_fan_glide.png");
      await page.screenshot({ path: stills.fan });
    }
    if (!stills.dive && d >= Math.min(104, PARAMS.viaductRelD + 16) && !holding && !broke) {
      stills.dive = path.join(OUT_DIR, "viaduct_03_dive.png");
      await page.screenshot({ path: stills.dive });
    }
    if (!stills.hit && (broke || d >= 119.0)) {
      stills.hit = path.join(OUT_DIR, "viaduct_04_hit.png");
      await page.screenshot({ path: stills.hit });
    }
    await sleep(22);
  }
  if (holding) {
    await page.keyboard.up("Space");
    holding = false;
  }

  await waitFor(page, () => window.__squishyRange.getState().phase === "tally", 12000);
  await sleep(450);
  stills.stop = path.join(OUT_DIR, "viaduct_05_stop.png");
  await page.screenshot({ path: stills.stop });

  const finalState = await page.evaluate(() => window.__squishyRange.getState());
  const samples = await page.evaluate(() => window.__squishyRange.stopSampling());
  const camCheck = cameraSummary(samples);

  // Verify free-kit card hides the Shop offer, AND post-run tally LookPan works (key pan + Back to Boop)
  const offerHiddenOnFreeCard = await page.evaluate(() => Boolean(document.getElementById("btn-range-shop-offer")?.hidden));
  await page.keyboard.down("KeyA");
  await sleep(750);
  await page.keyboard.up("KeyA");
  await sleep(250);
  const tallyPan = await page.evaluate(() => {
    const s = window.__squishyRange.getState();
    return { active: Boolean(s.look?.active), ox: +Number(s.look?.off?.[0] || 0).toFixed(2), homeBtn: Boolean(s.tabs?.home) };
  });
  if (tallyPan.homeBtn) {
    await page.click("#btn-range-home");
    await sleep(600);
  }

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
    startView,
    startTabs,
    shopSnap,
    panSnap,
    tallyPan,
    offerHiddenOnFreeCard,
    fullPullSnap,
    launchSnap,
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
      startView.ok &&
      Boolean(startTabs?.right) &&
      Boolean(shopSnap?.open && shopSnap?.freeLoadout && shopSnap?.flightKeys?.includes("glide") && shopSnap?.flightKeys?.includes("sling_long") && shopSnap?.wearWorked) &&
      Boolean(panSnap?.away && panSnap?.tabs?.left && panSnap?.tabs?.home) &&
      Boolean(tallyPan?.active && tallyPan?.ox < -0.5) &&
      offerHiddenOnFreeCard &&
      Boolean(fullPullSnap?.aim?.pull >= 0.98 && fullPullSnap?.arrowPts >= 6 && fullPullSnap?.gauge && fullPullSnap.gauge.pull >= 0.98) &&
      finalState.lastRun?.result === "clear" &&
      roomUi.loadoutVisible &&
      roomUi.moneyHidden &&
      roomUi.rubberActive &&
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
  // The Open Field is in the stage list (the bar names each course one time)
  await page.evaluate(() =>
    window.__squishy.sendCommand({ cmd: "range_kit", sling: 3, cannon: 3, helmet: 2, kneepads: 2, chestpad: 2, glide: 2, open: 6 })
  );
  await waitFor(page, () => (window.__squishyRange.getState().coursesOpen || []).length === 2, 10000);
  await page.click("#btn-range-stages");
  await page.click("#btn-range-course-field");
  await waitFor(
    page,
    () => {
      const s = window.__squishyRange.getState();
      return s.course === "field" && s.phase === "room";
    },
    10000
  );
  // Non-default material (Rubber by default)
  await pickMaterial(page);
  await waitFor(page, (sel) => Boolean(document.querySelector(sel)?.classList.contains("on")), 5000, PARAMS.matBtn);
  await sleep(350);

  const startView = await checkStartView(page);
  const roomText = await page.evaluate(checkPlaySpaceText);
  const stills = {};
  // 1. Untouched start view of Open Field (Boop + ring + launcher + first 40 m fan + right edge tab)
  stills.start = path.join(OUT_DIR, "field_00_start.png");
  await page.screenshot({ path: stills.start });
  const startTabs = await page.evaluate(() => window.__squishyRange.getState().tabs);

  // 1b. Pan right across Open Field via real pointer hold on right edge tab (shows endless fans/pads/kickers + both tabs + Back to Boop)
  const fTabBox = await page.locator("#range-pan-right").boundingBox();
  await page.mouse.move(fTabBox.x + fTabBox.width / 2, fTabBox.y + fTabBox.height / 2);
  await page.mouse.down();
  await sleep(1100);
  await page.mouse.up();
  await sleep(350);
  const panSnap = await page.evaluate(() => {
    const s = window.__squishyRange.getState();
    return { away: Boolean(s.plan?.away), cx: +Number(s.frame?.cx || 0).toFixed(1), tabs: s.tabs };
  });
  stills.pan = path.join(OUT_DIR, "field_00b_pan.png");
  await page.screenshot({ path: stills.pan });
  await page.click("#btn-range-home");
  await waitFor(page, () => window.__squishyRange.getState().plan?.away === false, 5000);
  await sleep(250);

  // 1c. Verify Shop works on Open Field too (Flight gear populated + Free loadout)
  await page.click("#btn-range-shop");
  await waitFor(page, () => window.__squishyRange.getState().shop?.open === true, 5000);
  const fieldShop = await page.evaluate(() => {
    const s = window.__squishyRange.getState();
    const fl = (s.shop?.model?.classes || []).find((c) => c.key === "flight");
    return { open: Boolean(s.shop?.open), freeLoadout: Boolean(s.shop?.model?.freeLoadout), flightKeys: (fl?.items || []).map((i) => i.key) };
  });
  await page.keyboard.press("Escape");
  await waitFor(page, () => window.__squishyRange.getState().shop?.open === false, 5000);

  // Zoom in with wheel to a crisp readable flight view (~1.75x, w ~17.5 m)
  await wheelZoomTo(page, 1.75);

  await page.evaluate(() => window.__squishyRange.startSampling());
  const launchSnap = await dragLaunch(page, PARAMS.fieldPull, PARAMS.fieldAng);
  await waitFor(page, () => window.__squishyRange.getState().phase === "flight", 5000);

  let holding = false;
  let prevD = 0;
  let prevY = 5;
  let prevT = Date.now();
  let vx = 20;
  let vy = 10;
  let maxDist = 0;
  let flightText = null;
  const tStart = Date.now();

  while (Date.now() - tStart < 85000) {
    const st = await page.evaluate(() => window.__squishyRange.getState());
    if (st.phase !== "flight") break;
    const now = Date.now();
    const dt = (now - prevT) / 1000;
    const d = Number(st.distM) || 0;
    const y = Number(st.com?.[1]) || 0;
    if (dt >= 0.012 && dt <= 0.18) {
      vx = 0.65 * vx + 0.35 * ((d - prevD) / dt);
      vy = 0.65 * vy + 0.35 * ((y - prevY) / dt);
    }
    prevD = d;
    prevY = y;
    prevT = now;
    if (d > maxDist) maxDist = d;

    // Forgiving position-anchored swoop-chain Space-hold policy on 80 m repeating sections starting at x=40
    let wantHold = false;
    const nearFloor = y < 0.75;
    let loc = 0;
    if (d >= 12.0 && !nearFloor) {
      if (d < 30) {
        wantHold = d >= 22.0;
      } else {
        const sec = Math.max(0, Math.floor((d - 40) / 80));
        loc = d - (40 + sec * 80);
        const odd = sec % 2 === 1;
        const fanX = odd ? 2 : 0;
        const targets = odd ? [26.5, 49.0, 66.0] : [25.0, 48.5, 65.0];
        if ((Math.abs(loc - fanX) <= 10.0 || loc >= 66.0) && y < 23.0) {
          wantHold = true;
        } else if (y > 14.0 && vx < 16.0 && vy < 2.0) {
          wantHold = false;
        } else {
          let diving = false;
          for (const tx of targets) {
            const dx = tx - loc;
            if (dx >= -1.5 && dx <= 4.5 && y < 6.5 && vy < 1.5) diving = true;
          }
          if (diving) wantHold = false;
          else if (vy > 3.5) wantHold = false;
          else wantHold = true;
        }
      }
    }

    if (wantHold !== holding) {
      if (wantHold) await page.keyboard.down("Space");
      else await page.keyboard.up("Space");
      holding = wantHold;
    }

    if (!flightText && d >= 60) {
      flightText = await page.evaluate(checkPlaySpaceText);
    }
    // Take pad-chain still safely while climbing right off a pad/kicker/cushion so screenshot never interrupts descent!
    if (!stills.chain && d >= 95 && y >= 1.8 && y <= 6.8 && vy > 0.5 && loc >= 18 && loc <= 72) {
      stills.chain = path.join(OUT_DIR, "field_01_pad_chain.png");
      await page.screenshot({ path: stills.chain });
    }
    // Take far-run still strictly PAST 500 m!
    if (!stills.far && d >= 515) {
      stills.far = path.join(OUT_DIR, "field_02_far_run.png");
      await page.screenshot({ path: stills.far });
    }
    if (d >= 540 && y <= 9.0 && stills.far && !stills.far2) {
      await page.screenshot({ path: stills.far });
      stills.far2 = true;
    }
    if (d >= 700 && stills.far) break;
    await sleep(18);
  }
  if (holding) {
    await page.keyboard.up("Space");
    holding = false;
  }

  const stNow = await page.evaluate(() => window.__squishyRange.getState());
  if (!stills.chain) {
    stills.chain = path.join(OUT_DIR, "field_01_pad_chain.png");
    await page.screenshot({ path: stills.chain });
  }
  if (!stills.far) {
    stills.far = path.join(OUT_DIR, "field_02_far_run.png");
    await page.screenshot({ path: stills.far });
  }
  if (stNow.phase === "flight") {
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "range_end" }));
    await waitFor(page, () => window.__squishyRange.getState().phase === "tally", 5000);
  }
  await sleep(400);
  const finalState = await page.evaluate(() => window.__squishyRange.getState());
  const samples = await page.evaluate(() => window.__squishyRange.stopSampling());
  const camCheck = cameraSummary(samples);

  // Verify free-kit card hides Shop offer AND endless LookPan works at >500m tally
  const offerHiddenOnFreeCard = await page.evaluate(() => Boolean(document.getElementById("btn-range-shop-offer")?.hidden));
  const tallyTabs = await page.evaluate(() => window.__squishyRange.getState().tabs);
  await page.keyboard.down("KeyD");
  await sleep(600);
  await page.keyboard.up("KeyD");
  await sleep(250);
  const tallyPan = await page.evaluate(() => {
    const s = window.__squishyRange.getState();
    return { active: Boolean(s.look?.active), ox: +Number(s.look?.off?.[0] || 0).toFixed(2), homeBtn: Boolean(s.tabs?.home) };
  });

  const videoPath = await page.video().path();
  await ctx.close();
  const clip = saveVideoAsMp4(videoPath, path.join(OUT_DIR, "field_run.mp4"));
  const bestDist = Math.max(maxDist, Number(finalState.lastRun?.measures?.distance_m) || 0);

  return {
    errors,
    startView,
    startTabs,
    panSnap,
    fieldShop,
    launchSnap,
    tallyTabs,
    tallyPan,
    offerHiddenOnFreeCard,
    roomTextViolations: roomText.out,
    maxDistM: +bestDist.toFixed(1),
    fieldBestM: Number(finalState.fieldBestM) || 0,
    result: finalState.lastRun?.result || "",
    flightTextViolations: flightText ? flightText.out : [],
    camCheck,
    stills: { start: stills.start, pan: stills.pan, chain: stills.chain, far: stills.far },
    clip,
    ok:
      errors.length === 0 &&
      startView.ok &&
      Boolean(startTabs?.right) &&
      Boolean(panSnap?.away && panSnap?.tabs?.left && panSnap?.tabs?.right && panSnap?.tabs?.home) &&
      Boolean(fieldShop?.open && fieldShop?.freeLoadout && fieldShop?.flightKeys?.includes("glide")) &&
      Boolean(launchSnap?.gauge && launchSnap.gauge.pull >= 0.7) &&
      Boolean(tallyTabs?.left && tallyTabs?.right && tallyPan?.active && tallyPan?.ox > 0.5) &&
      offerHiddenOnFreeCard &&
      roomText.out.length === 0 &&
      bestDist > 500 &&
      (flightText ? flightText.out.length === 0 : true) &&
      camCheck.ok,
  };
}

async function runPyodideProof(browser) {
  const prevDir = path.join(os.tmpdir(), "fly_preview_dist");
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
    await page.evaluate(() =>
      window.__squishy.sendCommand({ cmd: "range_kit", sling: 3, cannon: 3, helmet: 2, kneepads: 2, chestpad: 2, glide: 2, open: 6 })
    );
    await waitFor(page, () => (window.__squishyRange.getState().coursesOpen || []).length === 2, 10000);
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

    // 2. Determinism after Again (R) inside real Pyodide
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
    console.log("=== 2. Brick Viaduct 1920x1080 real GPU stills + clip (Rubber) ===");
    report.viaduct = await runViaductCapture(browser, port);
    console.log("viaduct:", JSON.stringify({ ok: report.viaduct.ok, start: report.viaduct.startView, result: report.viaduct.result, renderer: report.viaduct.renderer, cam: report.viaduct.camCheck }));

    console.log("=== 3. Open Field 1920x1080 real GPU stills + clip (Rubber, >500m) ===");
    report.field = await runFieldCapture(browser, port);
    console.log("field:", JSON.stringify({ ok: report.field.ok, start: report.field.startView, maxDistM: report.field.maxDistM, best: report.field.fieldBestM, cam: report.field.camCheck }));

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
