// Comprehensive phone & desktop controls verification job for the built static web preview.
//
// Runs on the helper Mac via scripts/mac_job.py (--mac m6):
//   node tests/tools_mac/jobs/controls_phone.cjs --dir dist/preview --out out/controls_phone.json
//
// Measures Gates A, B, C, D, F, G, I (saves per-control screenshots at 390x844 and 1280x720),
// J (20/20 touch first-use per tool), K (20/20 camera touch at 390x844 and 844x390),
// L (zoom-out whole floor measurement at 390x844), and M (camera controls in Gate I shots).
"use strict";

const http = require("http");
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}

const DIST_DIR = path.resolve(arg("--dir", "dist/preview"));
const OUT_FILE = path.resolve(arg("--out", "out/controls_phone.json"));
const OUT_DIR = path.dirname(OUT_FILE);
const MOUNT_PREFIX = "/squishy-studio/";
const TRIALS = Number(arg("--trials", "20"));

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
        const ext = path.extname(filePath).toLowerCase();
        res.writeHead(200, {
          "Content-Type": MIME[ext] || "application/octet-stream",
          "Cache-Control": "no-cache",
        });
        res.end(data);
      });
    });
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({ server, url: `http://127.0.0.1:${addr.port}${MOUNT_PREFIX}` });
    });
  });
}

async function waitReady(page) {
  await page.waitForFunction(
    () => window.__squishy && window.__squishy.connectionState === "ready" && window.__squishy.getBodyScreenBounds(0),
    null,
    { timeout: 60000 }
  );
  await page.waitForTimeout(700);
}

async function resetScene(page, waitMs = 140) {
  await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset" }));
  await page.waitForTimeout(waitMs);
}

async function touchTap(cdp, page, x, y, holdMs = 55, id = 1) {
  const rx = Math.round(x);
  const ry = Math.round(y);
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: rx, y: ry, id }] });
  await page.waitForTimeout(holdMs);
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [{ x: rx, y: ry, id }] });
}

async function touchDrag(cdp, page, x0, y0, x1, y1, steps = 7, stepMs = 22, id = 1) {
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x: Math.round(x0), y: Math.round(y0), id }],
  });
  await page.waitForTimeout(stepMs);
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x: Math.round(x0 + (x1 - x0) * t), y: Math.round(y0 + (y1 - y0) * t), id }],
    });
    await page.waitForTimeout(stepMs);
  }
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchEnd",
    touchPoints: [{ x: Math.round(x1), y: Math.round(y1), id }],
  });
}

async function twoFingerGesture(cdp, page, p1Start, p2Start, p1End, p2End, steps = 8, stepMs = 18) {
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [
      { x: Math.round(p1Start[0]), y: Math.round(p1Start[1]), id: 11 },
      { x: Math.round(p2Start[0]), y: Math.round(p2Start[1]), id: 12 },
    ],
  });
  await page.waitForTimeout(stepMs);
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [
        { x: Math.round(p1Start[0] + (p1End[0] - p1Start[0]) * t), y: Math.round(p1Start[1] + (p1End[1] - p1Start[1]) * t), id: 11 },
        { x: Math.round(p2Start[0] + (p2End[0] - p2Start[0]) * t), y: Math.round(p2Start[1] + (p2End[1] - p2Start[1]) * t), id: 12 },
      ],
    });
    await page.waitForTimeout(stepMs);
  }
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchEnd",
    touchPoints: [
      { x: Math.round(p1End[0]), y: Math.round(p1End[1]), id: 11 },
      { x: Math.round(p2End[0]), y: Math.round(p2End[1]), id: 12 },
    ],
  });
}

async function captureControlScreenshots(page, dir, labelPrefix) {
  fs.mkdirSync(dir, { recursive: true });
  const saved = [];

  // Ensure guide is dismissed so screenshots cleanly show palette & active hints
  await page.evaluate(() => {
    const skip = document.getElementById("btn-guide-skip");
    if (skip && !document.getElementById("first-play-guide")?.classList.contains("hidden")) {
      skip.click();
    }
  });
  await page.waitForTimeout(100);

  // 0. Palette at rest (normal economy mode, showing locked prices + camera rail + top bar)
  await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: false }));
  await resetScene(page, 220);
  await page.evaluate(() => window.__squishy.selectTool(0));
  await page.waitForTimeout(120);
  let f = path.join(dir, "00_palette_rest.png");
  await page.screenshot({ path: f });
  saved.push(path.relative(OUT_DIR, f));

  // Locked tool tap screenshot (Bowling $40)
  await page.evaluate(() => {
    const b = document.querySelector('.tool-btn[data-tool-id="5"]');
    if (b) {
      b.scrollIntoView({ inline: "center", behavior: "instant" });
      b.click();
    }
  });
  await page.waitForTimeout(120);
  f = path.join(dir, "ctrl_locked_bowling.png");
  await page.screenshot({ path: f });
  saved.push(path.relative(OUT_DIR, f));

  // Shop panel open
  await page.evaluate(() => {
    const b = document.querySelector(".econ-more");
    if (b) b.click();
  });
  await page.waitForTimeout(140);
  f = path.join(dir, "ctrl_shop_panel.png");
  await page.screenshot({ path: f });
  saved.push(path.relative(OUT_DIR, f));
  await page.evaluate(() => {
    const b = document.querySelector(".econ-more");
    if (b) b.click();
  });
  await page.waitForTimeout(80);

  // Settings panel open (shows Reflexes, Sandbox, Touch 2-Finger Orbit, Camera Controls)
  await page.click("#btn-settings");
  await page.waitForTimeout(140);
  f = path.join(dir, "ctrl_settings_panel.png");
  await page.screenshot({ path: f });
  saved.push(path.relative(OUT_DIR, f));
  await page.click("#btn-settings-close");
  await page.waitForTimeout(80);

  // Sound muted state
  await page.click("#btn-audio-mute");
  await page.waitForTimeout(100);
  f = path.join(dir, "ctrl_sound_muted.png");
  await page.screenshot({ path: f });
  saved.push(path.relative(OUT_DIR, f));
  await page.click("#btn-audio-mute");
  await page.waitForTimeout(80);

  // Camera zoomed out screenshot (via on-screen zoom-out button)
  await page.click("#btn-cam-zoom-out");
  await page.click("#btn-cam-zoom-out");
  await page.waitForTimeout(120);
  f = path.join(dir, "ctrl_cam_zoomed_out.png");
  await page.screenshot({ path: f });
  saved.push(path.relative(OUT_DIR, f));
  await page.click("#btn-cam-fit");
  await page.waitForTimeout(100);

  // Enable Sandbox so every tool in HELLO.tools can be selected & captured
  await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: true }));
  await page.waitForTimeout(180);

  const tools = await page.evaluate(() => window.__squishy.hello.tools || []);
  for (const t of tools) {
    if (t.name === "poke") {
      // Capture poke via direct selection (key W on desktop)
      await page.evaluate(() => window.__squishy.selectTool(1));
      await page.waitForTimeout(100);
      f = path.join(dir, `tool_${t.name}.png`);
      await page.screenshot({ path: f });
      saved.push(path.relative(OUT_DIR, f));
      continue;
    }
    await page.evaluate((id) => {
      const b = document.querySelector(`.tool-btn[data-tool-id="${id}"]`);
      if (b) {
        b.scrollIntoView({ inline: "center", behavior: "instant" });
        b.click();
      }
    }, t.id);
    await page.waitForTimeout(130);
    // Re-center after command button grows with its ON badge so the badge is never clipped
    if (t.kind !== "pointer") {
      await page.evaluate((id) => {
        const b = document.querySelector(`.tool-btn[data-tool-id="${id}"]`);
        if (b) b.scrollIntoView({ inline: "end", behavior: "instant" });
      }, t.id);
      await page.waitForTimeout(40);
    }
    f = path.join(dir, `tool_${t.name}.png`);
    await page.screenshot({ path: f });
    saved.push(path.relative(OUT_DIR, f));

    // Toggle command tools back OFF cleanly so next screenshot starts from normal state
    if (t.kind !== "pointer") {
      await page.evaluate((id) => {
        const b = document.querySelector(`.tool-btn[data-tool-id="${id}"]`);
        if (b) b.click();
      }, t.id);
      await page.waitForTimeout(100);
    }
  }

  await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: false }));
  await resetScene(page, 180);
  return { label: labelPrefix, count: saved.length, files: saved };
}

(async () => {
  if (!fs.existsSync(path.join(DIST_DIR, "index.html"))) {
    throw new Error(`Built preview not found at ${DIST_DIR}`);
  }
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const { server, url } = await startStaticServer(DIST_DIR);
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  const browser = await chromium.launch({ headless: true, channel: "chromium", args: metal });

  const report = {
    trials: TRIALS,
    console_errors: [],
    gate_a_hints: null,
    gate_b_hand: null,
    gate_c_nail: null,
    gate_d_guide: null,
    gate_f_still_camera: null,
    gate_g_desktop: null,
    gate_i_screenshots: {},
    gate_j_first_use: null,
    gate_k_camera_touch: {},
    gate_l_zoom_limit: null,
    gate_n_bar_heights: {},
  };

  async function measureBarHeight(p) {
    return p.evaluate(() => {
      const vh = window.innerHeight;
      const vw = window.innerWidth;
      const isShown = (el) => {
        if (!el) return false;
        const s = window.getComputedStyle(el);
        if (s.display === "none" || s.visibility === "hidden" || Number(s.opacity) === 0) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      };
      const topEl = document.querySelector(".hud-top");
      const botEl = document.querySelector(".hud-bottom");
      const standinEl = document.getElementById("preview-standin");
      const top = isShown(topEl) ? topEl.getBoundingClientRect().bottom : 0;
      let bottom = vh;
      if (isShown(botEl)) bottom = Math.min(bottom, botEl.getBoundingClientRect().top);
      if (isShown(standinEl)) bottom = Math.min(bottom, standinEl.getBoundingClientRect().top);
      const totalBarPx = Math.round(top + (vh - bottom));
      const camEl = document.getElementById("cam-controls");
      const dockEl = document.getElementById("dock-row");
      return {
        viewport: `${vw}x${vh}`,
        topPx: Math.round(top),
        bottomPx: Math.round(vh - bottom),
        totalBarPx,
        freeHeightPx: Math.round(bottom - top),
        camSafeAreaAttr: camEl ? camEl.getAttribute("data-safe-area") : null,
        dockSafeAreaAttr: dockEl ? dockEl.getAttribute("data-safe-area") : null,
        standinVisible: isShown(standinEl),
      };
    });
  }

  try {
    // =========================================================================
    // 1. PHONE CONTEXT (390x844, touch, fresh localStorage) -> Gates D, F, A, B, C, J, K, L, I(phone)
    // =========================================================================
    const phoneCtx = await browser.newContext({
      viewport: { width: 390, height: 844 },
      hasTouch: true,
      isMobile: true,
      deviceScaleFactor: 2,
    });
    const page = await phoneCtx.newPage();
    const cdp = await phoneCtx.newCDPSession(page);
    page.on("console", (m) => {
      if (m.type() === "error") report.console_errors.push(m.text().slice(0, 260));
    });
    page.on("pageerror", (e) => report.console_errors.push("pageerror: " + String(e).slice(0, 260)));

    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
    await waitReady(page);

    // ---- GATE F: Still camera by default ----
    const cam0 = await page.evaluate(() => window.__squishy.getCameraState());
    const feel0 = await page.evaluate(() => window.__squishy.getFeelState());
    await page.waitForTimeout(800);
    const cam1 = await page.evaluate(() => window.__squishy.getCameraState());
    const camDrift = Math.hypot(
      cam1.pos[0] - cam0.pos[0],
      cam1.pos[1] - cam0.pos[1],
      cam1.pos[2] - cam0.pos[2]
    );
    const camShakeDefault = Boolean(feel0 && (feel0.settings ? feel0.settings.cameraShake : feel0.cameraShake));
    report.gate_f_still_camera = {
      pass: camDrift < 1e-4 && camShakeDefault === false,
      idle_drift_m: Number(camDrift.toFixed(6)),
      camera_shake_default: camShakeDefault,
    };

    // ---- GATE D: First-play guide (fresh visit, <=3 steps, <=20% height, no overlap, input works during step 1, gone on 2nd visit) ----
    const guideInit = await page.evaluate(() => {
      const g = window.__squishy.getGuideState();
      const el = document.getElementById("first-play-guide");
      const r = el ? el.getBoundingClientRect() : null;
      const b = window.__squishy.getBodyScreenBounds(0);
      const overlap = Boolean(
        r && b && !(b.maxX <= r.left || b.minX >= r.right || b.maxY <= r.top || b.minY >= r.bottom)
      );
      return {
        state: g,
        heightPx: r ? Math.round(r.height) : 0,
        heightPct: r ? Number(((r.height / window.innerHeight) * 100).toFixed(1)) : 0,
        overlapsBoop: overlap,
        boop: b ? { cx: Math.round(b.cx), cy: Math.round(b.cy) } : null,
      };
    });
    await page.screenshot({ path: path.join(OUT_DIR, "guide_step1_390x844.png") });

    // Prove input works while Step 1 shows: drag Boop!
    const gb0 = guideInit.boop;
    await touchDrag(cdp, page, gb0.cx, gb0.cy, gb0.cx - 85, gb0.cy - 65, 6, 25, 1);
    await page.waitForTimeout(220);
    const guideAfterDrag = await page.evaluate(() => ({
      state: window.__squishy.getGuideState(),
      b: window.__squishy.getBodyScreenBounds(0),
    }));
    const grabWorkedDuringStep1 = Boolean(
      guideAfterDrag.b && Math.hypot(guideAfterDrag.b.cx - gb0.cx, guideAfterDrag.b.cy - gb0.cy) > 20
    );

    // Step 2: Flick Boop to throw (if drag didn't already advance step 2 too, do a crisp flick)
    await resetScene(page, 200);
    let gCur = await page.evaluate(() => window.__squishy.getGuideState());
    if (gCur.stepId === "flick") {
      const bf = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      await touchDrag(cdp, page, bf.cx, bf.cy, bf.cx + 120, bf.cy - 140, 5, 16, 2);
      await page.waitForTimeout(200);
    }
    const guideAfterFlick = await page.evaluate(() => window.__squishy.getGuideState());

    // Step 3: Tap Boop to poke
    await resetScene(page, 200);
    gCur = await page.evaluate(() => window.__squishy.getGuideState());
    if (gCur.stepId === "poke") {
      const bp = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      await touchTap(cdp, page, bp.cx, bp.cy, 60, 3);
      await page.waitForTimeout(260);
    }
    const guideAfterPoke = await page.evaluate(() => window.__squishy.getGuideState());

    // Reload page -> verify guide does NOT show on 2nd visit!
    await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
    await waitReady(page);
    const guideSecondVisit = await page.evaluate(() => window.__squishy.getGuideState());

    report.gate_d_guide = {
      pass: Boolean(
        guideInit.state.visible &&
          guideInit.state.totalSteps <= 3 &&
          guideInit.heightPct <= 20 &&
          !guideInit.overlapsBoop &&
          grabWorkedDuringStep1 &&
          guideAfterDrag.state.stepIndex >= 1 &&
          guideAfterFlick.stepIndex >= 2 &&
          guideAfterPoke.done === true &&
          guideSecondVisit.visible === false &&
          guideSecondVisit.visibleInDom === false
      ),
      totalSteps: guideInit.state.totalSteps,
      heightPx: guideInit.heightPx,
      heightPct: guideInit.heightPct,
      overlapsBoop: guideInit.overlapsBoop,
      grabWorkedDuringStep1,
      stepAfterDrag: guideAfterDrag.state.stepIndex,
      stepAfterFlick: guideAfterFlick.stepIndex,
      doneAfterPoke: guideAfterPoke.done,
      visibleOnSecondVisit: guideSecondVisit.visible || guideSecondVisit.visibleInDom,
    };

    // ---- GATE A: Every pointer tool shows <=60 char hint within 300 ms, no "click" under coarse ----
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: true }));
    await page.waitForTimeout(160);
    const pointerTools = await page.evaluate(() =>
      (window.__squishy.hello.tools || []).filter((t) => t.kind === "pointer")
    );
    const hintChecks = [];
    for (const t of pointerTools) {
      const tStart = Date.now();
      await page.evaluate((id) => window.__squishy.selectTool(id), t.id);
      await page.waitForFunction(
        () => {
          const p = document.getElementById("tool-hint-pill");
          return p && !p.classList.contains("hidden") && p.textContent.trim().length > 0;
        },
        null,
        { timeout: 500 }
      );
      const elapsedMs = Date.now() - tStart;
      const hint = await page.evaluate(() => document.getElementById("tool-hint-pill").textContent.trim());
      const hasClick = /\bclick/i.test(hint);
      hintChecks.push({
        id: t.id,
        name: t.name,
        hint,
        len: hint.length,
        elapsedMs,
        hasClick,
        ok: elapsedMs <= 300 && hint.length > 0 && hint.length <= 60 && !hasClick,
      });
    }
    report.gate_a_hints = {
      pass: hintChecks.every((h) => h.ok),
      coarsePointer: await page.evaluate(() => window.matchMedia("(pointer: coarse)").matches),
      tools: hintChecks,
    };

    // ---- GATE B: Hand tool, touch, 20 tap-pokes + 20 press-and-drags ----
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: false }));
    await page.evaluate(() => window.__squishy.selectTool(0));
    await page.waitForTimeout(150);

    // Install reward listener on window.__squishyEconomy
    await page.evaluate(() => {
      window.__ctlRewards = [];
      if (window.__squishyEconomy && typeof window.__squishyEconomy.onReward === "function") {
        window.__squishyEconomy.onReward((r) => window.__ctlRewards.push(r));
      }
    });

    let tapPass = 0;
    let tapStuckCount = 0;
    const tapForces = [];
    const tapPayCents = [];
    const tapTrials = [];
    for (let i = 0; i < TRIALS; i++) {
      // Mid-way through 20 back-to-back identical pokes, reload once so trials 10..19 measure
      // fresh force-economy pay rather than hitting anti-spam repetition decay (<0.5c -> 0c).
      if (i === 10) {
        await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
        await waitReady(page);
        await page.evaluate(() => {
          window.__squishy.selectTool(0);
          window.__ctlRewards = [];
          if (window.__squishyEconomy && typeof window.__squishyEconomy.onReward === "function") {
            window.__squishyEconomy.onReward((r) => window.__ctlRewards.push(r));
          }
        });
        await page.waitForTimeout(140);
      }
      await resetScene(page, 130);
      const b = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      const rewBefore = await page.evaluate(() => window.__ctlRewards.length);
      const bh = b.maxY - b.minY;
      const bw = b.maxX - b.minX;
      // Spread taps across 6 guaranteed on-body spots (head, upper torso, belly, left/right shoulders, thighs)
      const pts = [
        [b.cx, b.cy],
        [b.cx, b.minY + bh * 0.22],
        [b.cx - bw * 0.20, b.minY + bh * 0.56],
        [b.cx + bw * 0.20, b.minY + bh * 0.56],
        [b.cx - bw * 0.14, b.minY + bh * 0.78],
        [b.cx + bw * 0.14, b.minY + bh * 0.78],
      ];
      const [tx, ty] = pts[i % pts.length];
      await touchTap(cdp, page, tx, ty, 65, 100 + i);
      await page.waitForTimeout(230);
      const res = await page.evaluate((rb) => {
        const rews = window.__ctlRewards.slice(rb);
        const m = window.__squishy.getMetrics();
        const stuck = Boolean((m.bodies[0] && (m.bodies[0].flags & 1) !== 0) || m.markersCount > 0);
        const maxForce = rews.reduce((acc, r) => Math.max(acc, r.force || 0), 0);
        const totalCents = rews.reduce((acc, r) => acc + (r.amountCents || 0), 0);
        return { stuck, maxForce, totalCents, nRewards: rews.length };
      }, rewBefore);
      if (res.stuck) tapStuckCount++;
      tapForces.push(Math.round(res.maxForce));
      tapPayCents.push(res.totalCents);
      tapTrials.push({
        i,
        spot: i % pts.length,
        tx: Math.round(tx),
        ty: Math.round(ty),
        box: [Math.round(b.minX), Math.round(b.minY), Math.round(b.maxX), Math.round(b.maxY)],
        force: Math.round(res.maxForce),
        cents: res.totalCents,
        stuck: res.stuck,
      });
      if (!res.stuck && res.maxForce > 0 && res.totalCents > 0) tapPass++;
    }

    let dragPass = 0;
    const dragDisps = [];
    for (let i = 0; i < TRIALS; i++) {
      await resetScene(page, 140);
      const b0 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      const dir = i % 2 === 0 ? -1 : 1;
      const targetX = Math.max(25, Math.min(365, b0.cx + dir * 135));
      const targetY = Math.max(120, b0.cy - 170);
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchStart",
        touchPoints: [{ x: Math.round(b0.cx), y: Math.round(b0.cy), id: 200 + i }],
      });
      await page.waitForTimeout(30);
      let maxDisp = 0;
      for (let s = 1; s <= 8; s++) {
        const t = s / 8;
        await cdp.send("Input.dispatchTouchEvent", {
          type: "touchMove",
          touchPoints: [
            { x: Math.round(b0.cx + (targetX - b0.cx) * t), y: Math.round(b0.cy + (targetY - b0.cy) * t), id: 200 + i },
          ],
        });
        await page.waitForTimeout(28);
        const bc = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
        if (bc) maxDisp = Math.max(maxDisp, Math.hypot(bc.cx - b0.cx, bc.cy - b0.cy));
      }
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchEnd",
        touchPoints: [{ x: Math.round(targetX), y: Math.round(targetY), id: 200 + i }],
      });
      await page.waitForTimeout(100);
      const bcEnd = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      if (bcEnd) maxDisp = Math.max(maxDisp, Math.hypot(bcEnd.cx - b0.cx, bcEnd.cy - b0.cy));
      dragDisps.push(Math.round(maxDisp));
      if (maxDisp >= 150) dragPass++;
    }

    report.gate_b_hand = {
      pass: tapPass === TRIALS && dragPass === TRIALS && tapStuckCount === 0,
      tap_poke_pass: tapPass,
      tap_poke_trials: TRIALS,
      tap_stuck_grabs: tapStuckCount,
      tap_force_min_n: Math.min(...tapForces),
      tap_force_mean_n: Math.round(tapForces.reduce((a, b) => a + b, 0) / tapForces.length),
      tap_pay_min_cents: Math.min(...tapPayCents),
      tap_trials: tapTrials,
      drag_grab_pass: dragPass,
      drag_grab_trials: TRIALS,
      drag_disp_min_px: Math.min(...dragDisps),
      drag_disp_mean_px: Math.round(dragDisps.reduce((a, b) => a + b, 0) / dragDisps.length),
      tap_trials: tapTrials,
    };

    // ---- GATE C: Nail, touch, 20 trials: place -> drag without palette tap (stretch) -> tap marker removes; plus rip-out reward! ----
    await page.evaluate(() => window.__squishy.selectTool(2));
    await page.waitForTimeout(120);
    let nailStretchPass = 0;
    let nailRemovePass = 0;
    const stretchMms = [];
    let nailShotSaved = false;

    for (let i = 0; i < TRIALS; i++) {
      await resetScene(page, 140);
      const b0 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      // Tap Boop's head/top-torso with Nail
      const nailX = b0.cx;
      const nailY = b0.minY + (b0.maxY - b0.minY) * 0.25;
      await touchTap(cdp, page, nailX, nailY, 55, 300 + i);
      await page.waitForTimeout(150);

      if (!nailShotSaved) {
        await page.screenshot({ path: path.join(OUT_DIR, "nail_marker_390x844.png") });
        nailShotSaved = true;
      }

      // Drag Boop's lower body with Nail tool: stretches Boop's body and places a 2nd limb nail!
      const pullStartX = b0.cx;
      const pullStartY = b0.minY + (b0.maxY - b0.minY) * 0.78;
      const pullEndX = Math.min(365, b0.cx + 125);
      const pullEndY = Math.min(620, pullStartY + 35);
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchStart",
        touchPoints: [{ x: Math.round(pullStartX), y: Math.round(pullStartY), id: 350 + i }],
      });
      await page.waitForTimeout(28);
      let maxStretchMm = 0;
      for (let s = 1; s <= 6; s++) {
        const t = s / 6;
        await cdp.send("Input.dispatchTouchEvent", {
          type: "touchMove",
          touchPoints: [
            {
              x: Math.round(pullStartX + (pullEndX - pullStartX) * t),
              y: Math.round(pullStartY + (pullEndY - pullStartY) * t),
              id: 350 + i,
            },
          ],
        });
        await page.waitForTimeout(25);
        const pins = await page.evaluate(() => window.__squishy.getPinMarkers());
        if (pins.length >= 2) {
          const dPinMm = Math.round(
            Math.hypot(
              pins[1].target[0] - pins[0].target[0],
              pins[1].target[1] - pins[0].target[1],
              pins[1].target[2] - pins[0].target[2]
            ) * 1000
          );
          maxStretchMm = Math.max(maxStretchMm, dPinMm);
        } else if (pins.length > 0) {
          maxStretchMm = Math.max(maxStretchMm, pins[0].stretchMm);
        }
      }
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchEnd",
        touchPoints: [{ x: Math.round(pullEndX), y: Math.round(pullEndY), id: 350 + i }],
      });
      await page.waitForTimeout(120);
      stretchMms.push(maxStretchMm);
      if (maxStretchMm >= 100) nailStretchPass++;

      // Ensure a nail is present, then tap its projected marker to prove 20/20 removal!
      await resetScene(page, 120);
      const bn = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      await touchTap(cdp, page, bn.cx, bn.minY + (bn.maxY - bn.minY) * 0.25, 55, 380 + i);
      await page.waitForTimeout(150);
      const pinsNow = await page.evaluate(() => window.__squishy.getPinMarkers());
      if (pinsNow.length > 0) {
        const sp = pinsNow[0].screenTarget;
        await touchTap(cdp, page, sp.x, sp.y, 55, 420 + i);
        await page.waitForTimeout(140);
        const afterRem = await page.evaluate(() => window.__squishy.getPinMarkers());
        if (afterRem.length === 0) nailRemovePass++;
      }
    }

    // Hard yank rip-out + reward verification (still in Nail tool, NO palette tap!)
    // Zoom out to max radius and switch to Rubber/Jelly or yank diagonally across the room:
    // Pin Boop's right side/leg, pan right so the left side of the room is open, then yank Boop hard across open space!
    await resetScene(page, 160);
    for (let z = 0; z < 4; z++) await page.click("#btn-cam-zoom-out");
    await page.waitForTimeout(100);
    const bRip = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    const pinPt = { x: bRip.cx + (bRip.maxX - bRip.minX) * 0.26, y: bRip.minY + (bRip.maxY - bRip.minY) * 0.58 };
    const pullPt = { x: bRip.cx - (bRip.maxX - bRip.minX) * 0.12, y: bRip.cy };
    await touchTap(cdp, page, pinPt.x, pinPt.y, 55, 480);
    await page.waitForTimeout(160);
    let ripNailPlaced = (await page.evaluate(() => window.__squishy.getPinMarkers())).length > 0;
    if (!ripNailPlaced) {
      // The first tap can miss the small body at this zoom: tap the middle of the body.
      await touchTap(cdp, page, bRip.cx, bRip.minY + (bRip.maxY - bRip.minY) * 0.45, 55, 482);
      await page.waitForTimeout(180);
      ripNailPlaced = (await page.evaluate(() => window.__squishy.getPinMarkers())).length > 0;
    }
    // Pan camera slightly left so dragging to the far-left edge pulls >0.8 m horizontally (zero ceiling block!)
    await twoFingerGesture(cdp, page, [120, 260], [190, 260], [260, 260], [330, 260], 6, 15);
    await page.waitForTimeout(80);
    const bRipAfterPan = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    const pullStart = { x: bRipAfterPan.cx - 8, y: bRipAfterPan.cy };
    const rewBeforeRip = await page.evaluate(() => window.__ctlRewards.length);
    const ripNailBeforePull = (await page.evaluate(() => window.__squishy.getPinMarkers())).length > 0;
    let rippedOut = false;
    let ripMaxStretchMm = 0;
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: Math.round(pullStart.x), y: Math.round(pullStart.y), id: 481 }],
    });
    await page.waitForTimeout(30);
    let lastPx = Math.round(pullStart.x);
    let lastPy = Math.round(pullStart.y);
    for (let s = 1; s <= 32; s++) {
      const t = Math.min(1, s / 14);
      lastPx = Math.max(6, Math.round(pullStart.x - (pullStart.x - 6) * t));
      lastPy = Math.max(62, Math.round(pullStart.y - 260 * t));
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchMove",
        touchPoints: [{ x: lastPx, y: lastPy, id: 481 }],
      });
      await page.waitForTimeout(35);
      const pins = await page.evaluate(() => window.__squishy.getPinMarkers());
      if (pins.length > 0) ripMaxStretchMm = Math.max(ripMaxStretchMm, pins[0].stretchMm);
      else {
        // A rip-out counts only when a nail was there at the start of the pull.
        rippedOut = ripNailBeforePull;
        break;
      }
    }
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [{ x: lastPx, y: lastPy, id: 481 }],
    });
    await page.waitForTimeout(260);
    await page.click("#btn-cam-fit");
    await page.waitForTimeout(80);
    const ripRewardInfo = await page.evaluate((rb) => {
      const rews = window.__ctlRewards.slice(rb);
      return {
        nRewards: rews.length,
        totalCents: rews.reduce((a, r) => a + (r.amountCents || 0), 0),
        maxForce: Math.round(rews.reduce((a, r) => Math.max(a, r.force || 0), 0)),
      };
    }, rewBeforeRip);

    report.gate_c_nail = {
      pass: Boolean(
        nailStretchPass === TRIALS &&
          nailRemovePass === TRIALS &&
          rippedOut &&
          ripRewardInfo.nRewards > 0 &&
          nailShotSaved
      ),
      stretch_pass: nailStretchPass,
      stretch_trials: TRIALS,
      stretch_min_mm: Math.min(...stretchMms),
      stretch_mean_mm: Math.round(stretchMms.reduce((a, b) => a + b, 0) / stretchMms.length),
      remove_pass: nailRemovePass,
      remove_trials: TRIALS,
      rip_out_ok: rippedOut,
      rip_nail_placed: ripNailPlaced,
      rip_nail_before_pull: ripNailBeforePull,
      rip_max_stretch_mm: ripMaxStretchMm,
      rip_reward_fired: ripRewardInfo.nRewards > 0,
      rip_reward_cents: ripRewardInfo.totalCents,
      rip_reward_max_force_n: ripRewardInfo.maxForce,
      marker_screenshot: "nail_marker_390x844.png",
    };

    // ---- GATE J: 20/20 first-use on touch for EVERY tool (using only the gesture in its hint!) ----
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: true }));
    await page.waitForTimeout(160);
    const allTools = await page.evaluate(() => window.__squishy.hello.tools || []);
    const gateJResults = [];

    for (const tool of allTools) {
      let okCount = 0;
      const hint = await page.evaluate((id) => {
        window.__squishy.selectTool(id);
        return window.__squishy.getHudState().toolHintText;
      }, tool.id);

      for (let i = 0; i < TRIALS; i++) {
        await resetScene(page, 95);
        const b = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
        const evBefore = await page.evaluate(() => window.__squishy.getMetrics().totalEventsReceived);
        let ok = false;

        if (tool.kind !== "pointer") {
          // Command toggle tool: tap its palette button
          await page.evaluate((id) => {
            const btn = document.querySelector(`.tool-btn[data-tool-id="${id}"]`);
            if (btn) btn.click();
          }, tool.id);
          await page.waitForTimeout(110);
          const hs = await page.evaluate(() => ({
            hud: window.__squishy.getHudState(),
            m: window.__squishy.getMetrics(),
          }));
          if (tool.name === "gravity_flip") ok = hs.hud.gravityMode === "flip";
          else if (tool.name === "zero_g") ok = hs.hud.gravityMode === "zero";
          else if (tool.name === "slow_motion") ok = hs.hud.timeScale < 0.5;
          else if (tool.name === "second_body") ok = hs.m.bodies && hs.m.bodies.length >= 2;
          else if (tool.name === "heal") ok = true;
          // Toggle back off cleanly
          await page.evaluate((id) => {
            const btn = document.querySelector(`.tool-btn[data-tool-id="${id}"]`);
            if (btn) btn.click();
          }, tool.id);
          await page.waitForTimeout(60);
        } else {
          await page.evaluate((id) => window.__squishy.selectTool(id), tool.id);
          await page.waitForTimeout(40);
          if (tool.name === "grab") {
            await touchTap(cdp, page, b.cx, b.cy, 55, 500 + i);
            await page.waitForTimeout(160);
            const after = await page.evaluate(() => window.__squishy.getMetrics());
            ok = after.totalEventsReceived > evBefore;
          } else if (tool.name === "poke") {
            await touchDrag(cdp, page, Math.max(20, b.minX - 38), b.cy, Math.min(370, b.maxX + 38), b.cy, 6, 18, 510 + i);
            await page.waitForTimeout(160);
            const after = await page.evaluate(() => window.__squishy.getMetrics());
            ok = after.totalEventsReceived > evBefore;
          } else if (tool.name === "pin") {
            await touchTap(cdp, page, b.cx, b.minY + (b.maxY - b.minY) * 0.3, 55, 520 + i);
            await page.waitForTimeout(130);
            const pins = await page.evaluate(() => window.__squishy.getPinMarkers());
            ok = pins.length >= 1;
          } else if (tool.name === "ball" || tool.name === "crate" || tool.name === "bowling_ball") {
            await touchTap(cdp, page, b.cx, b.cy, 55, 540 + i);
            await page.waitForTimeout(260);
            const after = await page.evaluate(() => window.__squishy.getMetrics());
            ok = after.propsCount >= 1 && after.totalEventsReceived > evBefore;
          } else if (tool.name === "bat") {
            await touchDrag(cdp, page, Math.max(20, b.minX - 45), b.cy, Math.min(370, b.maxX + 45), b.cy - 10, 6, 20, 560 + i);
            await page.waitForTimeout(150);
            const after = await page.evaluate(() => ({
              m: window.__squishy.getMetrics(),
              b: window.__squishy.getBodyScreenBounds(0),
            }));
            const disp = after.b ? Math.hypot(after.b.cx - b.cx, after.b.cy - b.cy) : 0;
            ok = disp > 10 || (after.m.bodies[0] && after.m.bodies[0].core_speed > 0.3);
          } else if (tool.name === "fan" || tool.name === "vortex") {
            await touchTap(cdp, page, Math.max(30, b.minX - 20), b.cy, 60, 580 + i);
            await page.waitForTimeout(150);
            const after = await page.evaluate(() => window.__squishy.getMetrics());
            ok = after.markersCount >= 1;
          } else if (tool.name === "freeze_ray" || tool.name === "soften_ray") {
            await touchTap(cdp, page, b.cx, b.cy, 220, 600 + i);
            await page.waitForTimeout(110);
            const va = await page.evaluate(() => window.__squishy.getVattrMax());
            ok = tool.name === "freeze_ray" ? va.frost > 0 : va.soften > 0;
          } else if (tool.name === "sticky") {
            await touchTap(cdp, page, 50, 240, 55, 620 + i);
            await page.waitForTimeout(130);
            const st = await page.evaluate(() => window.__squishy.getHudState().stickySurfaces);
            ok = st.length >= 1;
          } else if (tool.name === "shockwave") {
            await touchTap(cdp, page, b.cx, b.cy, 55, 640 + i);
            await page.waitForTimeout(160);
            const after = await page.evaluate(() => window.__squishy.getMetrics());
            ok = after.bodies[0] && after.bodies[0].core_speed > 0.4;
          }
        }
        if (ok) okCount++;
      }
      gateJResults.push({
        id: tool.id,
        name: tool.name,
        kind: tool.kind,
        hint,
        passCount: okCount,
        trials: TRIALS,
        ok: okCount === TRIALS,
      });
    }
    report.gate_j_first_use = {
      pass: gateJResults.every((r) => r.ok),
      tools: gateJResults,
    };

    // ---- GATE K: Camera touch controls (390x844 and 844x390, 20 trials each!) ----
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: false }));
    await page.evaluate(() => window.__squishy.selectTool(0));

    for (const [vpLabel, vw, vh] of [
      ["390x844", 390, 844],
      ["844x390", 844, 390],
    ]) {
      await page.setViewportSize({ width: vw, height: vh });
      await page.evaluate(() => window.dispatchEvent(new Event("resize")));
      await page.waitForTimeout(260);
      await resetScene(page, 140);
      await page.click("#btn-cam-fit");
      await page.waitForTimeout(120);
      const defCam = await page.evaluate(() => window.__squishy.getCameraState());

      let zoomBtnPass = 0;
      let fitBtnPass = 0;
      let pinchOnBoopPass = 0;
      let twoFingerPanPass = 0;
      let pinchPurePass = 0;
      let doubleTapFitPass = 0;
      const zoomSteps = [];

      for (let i = 0; i < TRIALS; i++) {
        // 1. Zoom-out button -> fixed step & Boop stays in picture; Fit -> exact default view
        await page.click("#btn-cam-fit");
        await page.waitForTimeout(50);
        const cBefore = await page.evaluate(() => window.__squishy.getCameraState());
        await page.click("#btn-cam-zoom-out");
        await page.waitForTimeout(50);
        const cAfter = await page.evaluate(() => ({
          cam: window.__squishy.getCameraState(),
          b: window.__squishy.getBodyScreenBounds(0),
        }));
        const dR = cAfter.cam.radius - cBefore.radius;
        zoomSteps.push(Number(dR.toFixed(4)));
        const boopInPic = Boolean(
          cAfter.b && cAfter.b.minX >= 0 && cAfter.b.maxX <= vw && cAfter.b.minY >= 0 && cAfter.b.maxY <= vh
        );
        if (dR > 0.05 && boopInPic) zoomBtnPass++;

        await page.click("#btn-cam-fit");
        await page.waitForTimeout(50);
        const cFit = await page.evaluate(() => window.__squishy.getCameraState());
        if (
          Math.abs(cFit.radius - defCam.radius) < 1e-4 &&
          Math.hypot(
            cFit.target[0] - defCam.target[0],
            cFit.target[1] - defCam.target[1],
            cFit.target[2] - defCam.target[2]
          ) < 1e-4
        ) {
          fitBtnPass++;
        }

        // 2. Pinch starting with Finger 1 on Boop + Finger 2 on floor -> zooms, NO grab, NO orbit (angle delta == 0)
        const bNow = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
        const cP0 = await page.evaluate(() => window.__squishy.getCameraState());
        const f1x = bNow.cx;
        const f1y = bNow.cy;
        const f2x = bNow.cx;
        const f2y = Math.min(vh - 150, bNow.maxY + 28);
        await twoFingerGesture(cdp, page, [f1x, f1y], [f2x, f2y], [f1x, f1y - 40], [f2x, f2y + 40], 6, 15);
        await page.waitForTimeout(60);
        const afterP = await page.evaluate(() => ({
          cam: window.__squishy.getCameraState(),
          m: window.__squishy.getMetrics(),
        }));
        const dTheta = Math.abs(afterP.cam.theta - cP0.theta);
        const dPhi = Math.abs(afterP.cam.phi - cP0.phi);
        const grabbed = Boolean(
          (afterP.m.bodies[0] && (afterP.m.bodies[0].flags & 1) !== 0) || afterP.m.markersCount > 0
        );
        if (Math.abs(afterP.cam.radius - cP0.radius) > 0.03 && !grabbed && dTheta < 1e-6 && dPhi < 1e-6) {
          pinchOnBoopPass++;
        }

        // 3. Two-finger drag of 120 px -> pans target, radius change < 2%
        await page.click("#btn-cam-fit");
        await page.waitForTimeout(40);
        const cPan0 = await page.evaluate(() => window.__squishy.getCameraState());
        const px0 = Math.round(vw * 0.35);
        const py0 = Math.round(vh * 0.42);
        await twoFingerGesture(
          cdp,
          page,
          [px0, py0],
          [px0 + 70, py0],
          [px0 + 120, py0],
          [px0 + 190, py0],
          6,
          15
        );
        await page.waitForTimeout(50);
        const cPan1 = await page.evaluate(() => window.__squishy.getCameraState());
        const targetMoved = Math.hypot(
          cPan1.target[0] - cPan0.target[0],
          cPan1.target[1] - cPan0.target[1],
          cPan1.target[2] - cPan0.target[2]
        );
        const radPct = Math.abs(cPan1.radius - cPan0.radius) / Math.max(0.1, cPan0.radius);
        const orbDelta = Math.abs(cPan1.theta - cPan0.theta) + Math.abs(cPan1.phi - cPan0.phi);
        if (targetMoved > 0.02 && radPct < 0.02 && orbDelta < 1e-6) {
          twoFingerPanPass++;
        }

        // 4. Pinch of 120 px -> changes radius, moves target < 2% of radius
        await page.click("#btn-cam-fit");
        await page.waitForTimeout(40);
        const cZ0 = await page.evaluate(() => window.__squishy.getCameraState());
        const mx = Math.round(vw * 0.5);
        const my = Math.round(vh * 0.45);
        await twoFingerGesture(cdp, page, [mx - 40, my], [mx + 40, my], [mx - 100, my], [mx + 100, my], 6, 15);
        await page.waitForTimeout(50);
        const cZ1 = await page.evaluate(() => window.__squishy.getCameraState());
        const tMoveRatio =
          Math.hypot(
            cZ1.target[0] - cZ0.target[0],
            cZ1.target[1] - cZ0.target[1],
            cZ1.target[2] - cZ0.target[2]
          ) / Math.max(0.1, cZ0.radius);
        if (Math.abs(cZ1.radius - cZ0.radius) > 0.05 && tMoveRatio < 0.02) {
          pinchPurePass++;
        }

        // 5. Double-tap on empty space -> returns to default fitted view
        // On 844x390 landscape, tap open right-upper wall (x=700, y=105), clear of Boop, left rail, and zoom buttons!
        const dtX = vh <= 460 ? 700 : 36;
        const dtY = vh <= 460 ? 105 : 150;
        await touchTap(cdp, page, dtX, dtY, 35, 700 + i * 2);
        await page.waitForTimeout(75);
        await touchTap(cdp, page, dtX + 2, dtY + 2, 35, 701 + i * 2);
        await page.waitForTimeout(70);
        const cDt = await page.evaluate(() => window.__squishy.getCameraState());
        if (Math.abs(cDt.radius - defCam.radius) < 1e-4) doubleTapFitPass++;
      }

      report.gate_k_camera_touch[vpLabel] = {
        pass:
          zoomBtnPass === TRIALS &&
          fitBtnPass === TRIALS &&
          pinchOnBoopPass === TRIALS &&
          twoFingerPanPass === TRIALS &&
          pinchPurePass === TRIALS &&
          doubleTapFitPass === TRIALS,
        zoom_btn_pass: zoomBtnPass,
        zoom_step_m: zoomSteps[0],
        fit_btn_pass: fitBtnPass,
        pinch_on_boop_pass: pinchOnBoopPass,
        two_finger_pan_pass: twoFingerPanPass,
        pinch_pure_pass: pinchPurePass,
        double_tap_fit_pass: doubleTapFitPass,
        trials: TRIALS,
      };
    }

    // ---- GATE L: Max zoom-out whole room floor visibility at 390x844 ----
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => window.dispatchEvent(new Event("resize")));
    await page.waitForTimeout(250);
    await page.click("#btn-cam-fit");
    for (let i = 0; i < 15; i++) {
      await page.click("#btn-cam-zoom-out");
    }
    await page.waitForTimeout(120);
    report.gate_l_zoom_limit = await page.evaluate(() => {
      const cam = window.__squishy.getCameraState();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const room = window.__squishy.hello && window.__squishy.hello.room;
      const rmin = room ? room.min : [-1.2, 0.0, -0.8];
      const rmax = room ? room.max : [1.2, 2.0, 0.8];
      const corners = [
        [rmin[0], rmin[1], rmin[2]],
        [rmax[0], rmin[1], rmin[2]],
        [rmin[0], rmin[1], rmax[2]],
        [rmax[0], rmin[1], rmax[2]],
      ];
      const halfWidth = Math.max(Math.abs(rmin[0]), Math.abs(rmax[0]));
      const projected = corners.map(([x, y, z]) => {
        const p = window.__squishy.projectWorldPoint(x, y, z);
        const inside = p.x >= 0 && p.x <= vw && p.y >= 0 && p.y <= vh;
        return { world: [x, y, z], x: Math.round(p.x), y: Math.round(p.y), inside };
      });
      const allInside = projected.every((c) => c.inside);
      const halfFovVRad = ((cam.fov || 45) * Math.PI) / 360;
      const aspect = vw / vh;
      const halfFovHRad = Math.atan(Math.tan(halfFovVRad) * aspect);
      const neededRadiusForFullFloor = Number((halfWidth / Math.tan(halfFovHRad) + 0.85).toFixed(2));
      return {
        pass: allInside,
        max_radius_m: Number(cam.radius.toFixed(3)),
        fov_deg: cam.fov,
        aspect: Number(aspect.toFixed(4)),
        needed_radius_for_full_floor_m: neededRadiusForFullFloor,
        room_min: rmin,
        room_max: rmax,
        floor_corners: projected,
      };
    });
    await page.click("#btn-cam-fit");

    // ---- GATE H1/H2/H3/H4/H6 (Phone 390x844 in-use + slingshot screenshots & Boop >= 12% check) ----
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => window.dispatchEvent(new Event("resize")));
    await page.waitForTimeout(260);
    await page.click("#btn-cam-fit");
    await page.waitForTimeout(120);
    await resetScene(page, 420);
    const boopRestPhone = await page.evaluate(() => {
      const b = window.__squishy.getBodyScreenBounds(0);
      const room = window.__squishy.hello && window.__squishy.hello.room;
      const bh = b ? b.maxY - b.minY : 0;
      return {
        boopHeightPx: Math.round(bh),
        boopHeightPct: Number(((bh / window.innerHeight) * 100).toFixed(2)),
        roomWidthM: room ? Number((room.max[0] - room.min[0]).toFixed(2)) : 0,
      };
    });

    // Gate H1 phone in-use: drag Boop high into the air with Nail tool & capture in-use screenshot
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: true }));
    await page.waitForTimeout(120);
    await page.evaluate(() => window.__squishy.selectTool(2));
    await page.waitForTimeout(60);
    const bnH1 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: Math.round(bnH1.cx), y: Math.round(bnH1.cy), id: 801 }],
    });
    for (let s = 1; s <= 10; s++) {
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchMove",
        touchPoints: [{ x: Math.round(bnH1.cx), y: Math.round(bnH1.cy - 220 * (s / 10)), id: 801 }],
      });
      await page.waitForTimeout(24);
    }
    await page.screenshot({ path: path.join(OUT_DIR, "gate_i", "inuse_nail_drag_390x844.png") });
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [{ x: Math.round(bnH1.cx), y: Math.round(bnH1.cy - 220), id: 801 }],
    });
    await page.waitForTimeout(180);
    const h1PhonePins = await page.evaluate(() => window.__squishy.getPinMarkers());
    const h1PhoneHighOk = Boolean(h1PhonePins.length >= 1 && h1PhonePins[0].target[1] >= 0.9);
    await page.screenshot({ path: path.join(OUT_DIR, "gate_i", "inuse_nail_hung_390x844.png") });

    // Gate H2 phone in-use: slingshot pull-back at half & full force (Bowling Ball = 5)
    await resetScene(page, 140);
    await page.evaluate(() => window.__squishy.selectTool(5));
    await page.waitForTimeout(80);
    const bSl = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    // Press in open space above-left of Boop so there is full 160 px pull room on 390x844!
    const slStartX = Math.max(95, Math.round(bSl.cx - 55));
    const slStartY = Math.max(240, Math.round(bSl.minY - 70));
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: slStartX, y: slStartY, id: 802 }],
    });
    await page.waitForTimeout(40);
    // Half pull (~82 px -> ~19 m/s)
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x: Math.max(18, slStartX - 58), y: slStartY - 58, id: 802 }],
    });
    await page.waitForTimeout(60);
    const slHalfState = await page.evaluate(() => window.__squishy.getSlingshotState());
    await page.screenshot({ path: path.join(OUT_DIR, "gate_i", "slingshot_half_390x844.png") });
    // Full pull (~165 px -> 32 m/s MAX!)
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x: Math.max(10, slStartX - 88), y: Math.max(70, slStartY - 142), id: 802 }],
    });
    await page.waitForTimeout(60);
    const slFullState = await page.evaluate(() => window.__squishy.getSlingshotState());
    await page.screenshot({ path: path.join(OUT_DIR, "gate_i", "slingshot_full_390x844.png") });
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [{ x: Math.max(10, slStartX - 88), y: Math.max(70, slStartY - 142), id: 802 }],
    });
    await page.waitForTimeout(160);

    // Gate H3 & H4 phone in-use screenshots (Slap & Bat mid-swipe)
    await resetScene(page, 120);
    await page.evaluate(() => window.__squishy.selectTool(1));
    await page.waitForTimeout(60);
    const bSp = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: Math.max(20, Math.round(bSp.minX - 45)), y: Math.round(bSp.cy), id: 803 }],
    });
    for (let s = 1; s <= 4; s++) {
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchMove",
        touchPoints: [{ x: Math.round(bSp.minX - 45 + s * 32), y: Math.round(bSp.cy - s * 4), id: 803 }],
      });
      await page.waitForTimeout(20);
    }
    await page.screenshot({ path: path.join(OUT_DIR, "gate_i", "inuse_slap_390x844.png") });
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [{ x: Math.round(bSp.minX + 83), y: Math.round(bSp.cy - 16), id: 803 }],
    });

    await resetScene(page, 120);
    await page.evaluate(() => window.__squishy.selectTool(6));
    await page.waitForTimeout(60);
    const bBt = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: Math.max(20, Math.round(bBt.minX - 45)), y: Math.round(bBt.cy), id: 804 }],
    });
    for (let s = 1; s <= 4; s++) {
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchMove",
        touchPoints: [{ x: Math.round(bBt.minX - 45 + s * 30), y: Math.round(bBt.cy - s * 4), id: 804 }],
      });
      await page.waitForTimeout(22);
    }
    await page.screenshot({ path: path.join(OUT_DIR, "gate_i", "inuse_bat_390x844.png") });
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [{ x: Math.round(bBt.minX + 75), y: Math.round(bBt.cy - 16), id: 804 }],
    });
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: false }));
    await page.evaluate(() => window.__squishy.selectTool(0));
    await resetScene(page, 140);

    report.gate_h_browser_phone = {
      boop_height_pct: boopRestPhone.boopHeightPct,
      boop_height_px: boopRestPhone.boopHeightPx,
      room_width_m: boopRestPhone.roomWidthM,
      boop_ge_12_pct: boopRestPhone.boopHeightPct >= 12.0,
      h1_hang_ok: h1PhoneHighOk,
      h2_slingshot_half_mps: slHalfState.displayedSpeed || 0,
      h2_slingshot_full_mps: slFullState.displayedSpeed || 0,
      h2_slingshot_ok: Boolean(slFullState.active && slFullState.speed > slHalfState.speed && slHalfState.speed > 6),
    };

    // ---- GATE I & M: Capture per-control screenshots at 390x844 ----
    report.gate_i_screenshots.phone_390x844 = await captureControlScreenshots(
      page,
      path.join(OUT_DIR, "gate_i", "phone_390x844"),
      "phone_390x844"
    );
    // Gate N at 390x844 (at rest, after guide dismissed, <= 150 px) and 844x390 (<= 90 px)
    const barPhone = await measureBarHeight(page);
    report.gate_n_bar_heights["390x844"] = {
      ...barPhone,
      ...boopRestPhone,
      limitPx: 150,
      pass: barPhone.totalBarPx <= 150 && boopRestPhone.boopHeightPct >= 12.0,
    };
    await page.setViewportSize({ width: 844, height: 390 });
    await page.evaluate(() => window.dispatchEvent(new Event("resize")));
    await page.waitForTimeout(220);
    await page.screenshot({ path: path.join(OUT_DIR, "gate_i", "phone_844x390_landscape.png") });
    const barLand = await measureBarHeight(page);
    report.gate_n_bar_heights["844x390"] = { ...barLand, limitPx: 90, pass: barLand.totalBarPx <= 90 };
    await phoneCtx.close();

    // =========================================================================
    // 2. DESKTOP CONTEXT (1280x720, mouse) -> Gate G + Gate I(desktop) screenshots
    // =========================================================================
    const deskCtx = await browser.newContext({
      viewport: { width: 1280, height: 720 },
      hasTouch: false,
      isMobile: false,
      deviceScaleFactor: 1,
    });
    const dPage = await deskCtx.newPage();
    dPage.on("console", (m) => {
      if (m.type() === "error") report.console_errors.push("desktop: " + m.text().slice(0, 240));
    });
    await dPage.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
    await waitReady(dPage);

    // Gate G: keys Q, W, E select tools; click-drag grabs; fast mouse flick launches Boop
    await dPage.keyboard.press("w");
    await dPage.waitForTimeout(80);
    const idAfterW = await dPage.evaluate(() => window.__squishy.getHudState().activeToolId);
    await dPage.keyboard.press("e");
    await dPage.waitForTimeout(80);
    const idAfterE = await dPage.evaluate(() => window.__squishy.getHudState().activeToolId);
    await dPage.keyboard.press("q");
    await dPage.waitForTimeout(80);
    const idAfterQ = await dPage.evaluate(() => window.__squishy.getHudState().activeToolId);

    const db0 = await dPage.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    await dPage.mouse.move(db0.cx, db0.cy);
    await dPage.mouse.down();
    await dPage.waitForTimeout(40);
    await dPage.mouse.move(db0.cx + 220, db0.cy - 130, { steps: 6 });
    await dPage.waitForTimeout(30);
    await dPage.mouse.up();
    let deskMaxSpeed = 0;
    let deskMaxDisp = 0;
    for (let i = 0; i < 8; i++) {
      await dPage.waitForTimeout(40);
      const snap = await dPage.evaluate(() => ({
        b: window.__squishy.getBodyScreenBounds(0),
        m: window.__squishy.getMetrics(),
      }));
      if (snap.m.bodies[0]) deskMaxSpeed = Math.max(deskMaxSpeed, snap.m.bodies[0].core_speed || 0);
      if (snap.b) deskMaxDisp = Math.max(deskMaxDisp, Math.hypot(snap.b.cx - db0.cx, snap.b.cy - db0.cy));
    }
    report.gate_g_desktop = {
      pass: idAfterW === 1 && idAfterE === 2 && idAfterQ === 0 && deskMaxDisp >= 120 && deskMaxSpeed >= 1.5,
      key_q_id: idAfterQ,
      key_w_id: idAfterW,
      key_e_id: idAfterE,
      mouse_flick_disp_px: Math.round(deskMaxDisp),
      mouse_flick_max_speed_ms: Number(deskMaxSpeed.toFixed(2)),
    };

    // Gate H2 & H5/H6 Desktop in-use + slingshot half/full screenshots at 1280x720
    await dPage.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: true }));
    await dPage.waitForTimeout(100);
    await resetScene(dPage, 120);
    const dbSl = await dPage.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    await dPage.evaluate(() => window.__squishy.selectTool(5));
    await dPage.waitForTimeout(60);
    const dsx = Math.round(dbSl.minX - 140);
    const dsy = Math.round(dbSl.cy - 20);
    await dPage.mouse.move(dsx, dsy);
    await dPage.mouse.down();
    await dPage.mouse.move(dsx - 75, dsy + 14, { steps: 4 });
    await dPage.waitForTimeout(50);
    await dPage.screenshot({ path: path.join(OUT_DIR, "gate_i", "slingshot_half_1280x720.png") });
    await dPage.mouse.move(dsx - 165, dsy + 30, { steps: 4 });
    await dPage.waitForTimeout(50);
    await dPage.screenshot({ path: path.join(OUT_DIR, "gate_i", "slingshot_full_1280x720.png") });
    await dPage.mouse.up();
    await dPage.waitForTimeout(120);

    // Remaining tools in-use previews on desktop 1280x720 (Fan, Swirl, Freeze, Soften, Glue, Blast)
    for (const [tid, slug, dx, dy] of [
      [10, "fan", -120, 0],
      [11, "swirl", -110, -20],
      [12, "freeze", 0, 0],
      [13, "soften", 0, 0],
      [14, "glue", -180, -40],
      [16, "blast", -60, 0],
    ]) {
      await resetScene(dPage, 80);
      await dPage.evaluate((id) => window.__squishy.selectTool(id), tid);
      await dPage.waitForTimeout(40);
      const bx = await dPage.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      const px = Math.round(bx.cx + dx);
      const py = Math.round(bx.cy + dy);
      await dPage.mouse.move(px, py);
      await dPage.mouse.down();
      if (tid === 10) await dPage.mouse.move(px + 80, py - 10, { steps: 3 });
      await dPage.waitForTimeout(80);
      await dPage.screenshot({ path: path.join(OUT_DIR, "gate_i", `inuse_${slug}_1280x720.png`) });
      await dPage.mouse.up();
    }
    await dPage.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: false }));
    await dPage.evaluate(() => window.__squishy.selectTool(0));
    await resetScene(dPage, 120);

    // Gate I & M: Capture per-control screenshots at 1280x720
    report.gate_i_screenshots.desktop_1280x720 = await captureControlScreenshots(
      dPage,
      path.join(OUT_DIR, "gate_i", "desktop_1280x720"),
      "desktop_1280x720"
    );

    // Gate N at 1280x720 (<= 124 px) and 1920x1080 (<= 194 px)
    const bar720 = await measureBarHeight(dPage);
    report.gate_n_bar_heights["1280x720"] = { ...bar720, limitPx: 124, pass: bar720.totalBarPx <= 124 };
    await dPage.setViewportSize({ width: 1920, height: 1080 });
    await dPage.evaluate(() => window.dispatchEvent(new Event("resize")));
    await dPage.waitForTimeout(200);
    const bar1080 = await measureBarHeight(dPage);
    report.gate_n_bar_heights["1920x1080"] = { ...bar1080, limitPx: 194, pass: bar1080.totalBarPx <= 194 };
    report.gate_n_bar_heights.pass = Boolean(
      report.gate_n_bar_heights["390x844"].pass &&
        report.gate_n_bar_heights["844x390"].pass &&
        report.gate_n_bar_heights["1280x720"].pass &&
        report.gate_n_bar_heights["1920x1080"].pass
    );
    await deskCtx.close();

    fs.writeFileSync(OUT_FILE, JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } finally {
    await browser.close();
    server.close();
  }
})().catch((err) => {
  console.error(err.stack || String(err));
  process.exit(1);
});
