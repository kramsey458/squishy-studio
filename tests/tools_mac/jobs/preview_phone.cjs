// Phone & slow-device verification of the BUILT static web preview (dist/preview/).
//
// Runs on a helper computer via scripts/mac_job.py (--mac m6):
//   node tests/tools_mac/jobs/preview_phone.cjs --dir dist/preview --out out/preview_phone.json
//
// Serves dist/preview/ from a built-in static HTTP server under /squishy-studio/
// and tests:
//   1. Layout at 390x844, 844x390, and 768x1024 (no overlap with Boop, scrollable settings, >=44px buttons)
//   2. Audio unlock on first touch, fat-finger grab, multi-touch grab protection, flick throw,
//      Ball tap-to-throw hit on Boop, and clean background/resume (no burst, no stuck grab)
//   3. CPU slowdown 1x, 4x, and 6x (CDP Emulation.setCPUThrottlingRate applied to BOTH page and worker):
//      ticks/s, real-time ratio, tick costs, frame times, console errors
//   4. Playwright WebKit with an iPhone profile if installed on the helper machine
"use strict";

const http = require("http");
const fs = require("fs");
const path = require("path");
const { chromium, webkit, devices } = require("playwright");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}

const DIST_DIR = path.resolve(arg("--dir", "dist/preview"));
const OUT_FILE = path.resolve(arg("--out", "out/preview_phone.json"));
const OUT_DIR = path.dirname(OUT_FILE);
const MOUNT_PREFIX = "/squishy-studio/";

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

function pct(sorted, p) {
  return sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))] : null;
}

function mean(arr) {
  return arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : null;
}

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

async function inspectLayout(page, label, width, height, shotName) {
  await page.setViewportSize({ width, height });
  // Let resize + orientation camera framing + 2 rAFs settle
  await page.evaluate(() => window.dispatchEvent(new Event("resize")));
  await page.waitForTimeout(350);

  const check = await page.evaluate(() => {
    const boop = window.__squishy.getBodyScreenBounds(0);
    const rectsOverlap = (a, b) =>
      !(a.maxX <= b.left || a.minX >= b.right || a.maxY <= b.top || a.minY >= b.bottom);

    const hudEls = [
      { name: "hud-top", el: document.querySelector(".hud-top") },
      { name: "tool-bar", el: document.querySelector("#tool-bar") },
      { name: "preview-standin", el: document.querySelector("#preview-standin") },
    ];
    const overlaps = [];
    const hudBoxes = {};
    for (const h of hudEls) {
      if (!h.el) continue;
      const r = h.el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) continue;
      hudBoxes[h.name] = {
        left: Math.round(r.left),
        top: Math.round(r.top),
        right: Math.round(r.right),
        bottom: Math.round(r.bottom),
      };
      if (boop && rectsOverlap(boop, r)) {
        overlaps.push(h.name);
      }
    }

    const smallButtons = [];
    let minBtnW = Infinity;
    let minBtnH = Infinity;
    let visibleBtnCount = 0;
    for (const btn of document.querySelectorAll("button")) {
      const style = window.getComputedStyle(btn);
      if (style.display === "none" || style.visibility === "hidden") continue;
      const r = btn.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) continue;
      visibleBtnCount += 1;
      if (r.width < minBtnW) minBtnW = r.width;
      if (r.height < minBtnH) minBtnH = r.height;
      if (r.width < 43.5 || r.height < 43.5) {
        smallButtons.push({
          id: btn.id || btn.textContent.trim().slice(0, 20),
          w: Math.round(r.width),
          h: Math.round(r.height),
        });
      }
    }

    const standin = document.querySelector("#preview-standin");
    const standinRect = standin ? standin.getBoundingClientRect() : null;
    const labelVisible = Boolean(
      standin &&
        standinRect &&
        standinRect.width > 0 &&
        standinRect.height > 0 &&
        standin.textContent.includes("stand-in physics")
    );

    return {
      viewport: { width: window.innerWidth, height: window.innerHeight },
      boop: boop
        ? {
            minX: Math.round(boop.minX),
            minY: Math.round(boop.minY),
            maxX: Math.round(boop.maxX),
            maxY: Math.round(boop.maxY),
          }
        : null,
      hudBoxes,
      overlaps,
      visibleBtnCount,
      minBtnW: Number.isFinite(minBtnW) ? Math.round(minBtnW) : null,
      minBtnH: Number.isFinite(minBtnH) ? Math.round(minBtnH) : null,
      smallButtons,
      labelVisible,
    };
  });

  // Open settings panel and prove it scrolls cleanly
  await page.click("#btn-settings");
  await page.waitForTimeout(180);
  const settingsCheck = await page.evaluate(() => {
    const panel = document.getElementById("settings-panel");
    if (!panel) return { open: false };
    const style = window.getComputedStyle(panel);
    const before = panel.scrollTop;
    panel.scrollTop = 180;
    const after = panel.scrollTop;
    const closeBtn = document.getElementById("btn-settings-close");
    const cr = closeBtn ? closeBtn.getBoundingClientRect() : null;
    return {
      open: !panel.classList.contains("hidden"),
      overflowY: style.overflowY,
      clientHeight: Math.round(panel.clientHeight),
      scrollHeight: Math.round(panel.scrollHeight),
      scrolled: after > before,
      scrollTopAfter: Math.round(after),
      closeBtnSize: cr ? [Math.round(cr.width), Math.round(cr.height)] : null,
    };
  });
  await page.click("#btn-settings-close");
  await page.waitForTimeout(150);

  if (shotName) {
    await page.screenshot({ path: path.join(OUT_DIR, shotName) });
  }
  return { label, ...check, settings: settingsCheck };
}

async function attachWorkerThrottling(cdp) {
  const workerSessions = new Set();
  const pendingReplies = new Map();
  let nextMsgId = 1;

  cdp.on("Target.attachedToTarget", (ev) => {
    if (ev.targetInfo && ev.targetInfo.type === "worker") {
      workerSessions.add(ev.sessionId);
    }
  });
  cdp.on("Target.detachedFromTarget", (ev) => {
    workerSessions.delete(ev.sessionId);
  });
  cdp.on("Target.receivedMessageFromTarget", (ev) => {
    try {
      const msg = JSON.parse(ev.message);
      const res = pendingReplies.get(msg.id);
      if (res) {
        pendingReplies.delete(msg.id);
        res(msg);
      }
    } catch {
      // ignore non-json
    }
  });

  // flatten: false lets us route CDP commands directly to the dedicated Web Worker
  // via Target.sendMessageToTarget (Playwright's cdp.send ignores a 3rd sessionId arg).
  await cdp.send("Target.setAutoAttach", {
    autoAttach: true,
    waitForDebuggerOnStart: false,
    flatten: false,
  });

  function sendToWorker(sessionId, method, params) {
    return new Promise((resolve) => {
      const id = nextMsgId++;
      const timer = setTimeout(() => {
        pendingReplies.delete(id);
        resolve(null);
      }, 2000);
      pendingReplies.set(id, (msg) => {
        clearTimeout(timer);
        resolve(msg);
      });
      cdp
        .send("Target.sendMessageToTarget", {
          sessionId,
          message: JSON.stringify({ id, method, params }),
        })
        .catch(() => {
          clearTimeout(timer);
          pendingReplies.delete(id);
          resolve(null);
        });
    });
  }

  return async function setThrottle(rate) {
    await cdp.send("Emulation.setCPUThrottlingRate", { rate });
    let workerThrottled = 0;
    for (const sid of workerSessions) {
      const reply = await sendToWorker(sid, "Emulation.setCPUThrottlingRate", { rate });
      if (reply && !reply.error) workerThrottled += 1;
    }
    return workerThrottled;
  };
}

async function measureAtThrottle(page, setThrottle, rate, seconds = 6, workerSlowdown = 1) {
  const workerTargets = await setThrottle(rate);
  await page.evaluate((r) => {
    if (window.__squishyPreview && typeof window.__squishyPreview.setWorkerSlowdown === "function") {
      window.__squishyPreview.setWorkerSlowdown(r);
    }
  }, workerSlowdown);
  // Settle so adaptive tier stabilizes before measuring
  await page.waitForTimeout(2500);

  const start = await page.evaluate(() => {
    window.__iv = [];
    let last = performance.now();
    window.__ivStop = false;
    const step = (t) => {
      if (window.__ivStop) return;
      window.__iv.push(t - last);
      last = t;
      requestAnimationFrame(step);
    };
    requestAnimationFrame((t) => {
      last = t;
      requestAnimationFrame(step);
    });
    const hist = (window.__squishyPreview && window.__squishyPreview.perfHistory) || [];
    const lastP = hist[hist.length - 1] || null;
    return {
      wallMs: performance.now(),
      simTime: lastP ? lastP.sim_time : null,
      histLen: hist.length,
    };
  });

  await page.waitForTimeout(seconds * 1000);

  const end = await page.evaluate((startHistLen) => {
    window.__ivStop = true;
    const hist = (window.__squishyPreview && window.__squishyPreview.perfHistory) || [];
    const recent = hist.slice(startHistLen);
    const lastP = hist[hist.length - 1] || null;
    return {
      wallMs: performance.now(),
      simTime: lastP ? lastP.sim_time : null,
      recent,
      iv: (window.__iv || []).slice(3),
    };
  }, start.histLen);

  const sortedIv = end.iv.slice().sort((a, b) => a - b);
  const wallSec = Math.max(0.001, (end.wallMs - start.wallMs) / 1000);
  const measuredRtRatio =
    start.simTime != null && end.simTime != null ? (end.simTime - start.simTime) / wallSec : null;

  const tpsList = end.recent.map((r) => r.ticks_per_s).filter(Number.isFinite);
  const rtList = end.recent.map((r) => r.realtime_ratio).filter(Number.isFinite);
  const msList = end.recent.map((r) => r.tick_ms_mean).filter(Number.isFinite);
  const p95List = end.recent.map((r) => r.tick_ms_p95).filter(Number.isFinite);
  const subList = end.recent.map((r) => r.substeps_mean).filter(Number.isFinite);
  const lastSample = end.recent[end.recent.length - 1] || null;

  return {
    rate,
    worker_slowdown: workerSlowdown,
    worker_targets_throttled: workerTargets,
    samples: end.recent.length,
    ticks_per_s: tpsList.length ? Number(mean(tpsList).toFixed(2)) : null,
    realtime_ratio_wall: measuredRtRatio != null ? Number(measuredRtRatio.toFixed(3)) : null,
    realtime_ratio_worker: rtList.length ? Number(mean(rtList).toFixed(3)) : null,
    tick_ms_mean: msList.length ? Number(mean(msList).toFixed(2)) : null,
    tick_ms_p95: p95List.length ? Number(mean(p95List).toFixed(2)) : null,
    substeps_mean: subList.length ? Number(mean(subList).toFixed(2)) : null,
    effective_tick_hz: lastSample ? lastSample.effective_tick_hz : null,
    adapt_tier: lastSample ? lastSample.adapt_tier : null,
    frame_ms_p50: sortedIv.length ? Number(pct(sortedIv, 0.5).toFixed(2)) : null,
    frame_ms_p95: sortedIv.length ? Number(pct(sortedIv, 0.95).toFixed(2)) : null,
    frame_ms_p99: sortedIv.length ? Number(pct(sortedIv, 0.99).toFixed(2)) : null,
    raf_frames: sortedIv.length,
  };
}

async function runChromiumPhone(url) {
  const rep = {
    engine: "chromium",
    console_errors: [],
    failed_requests: [],
    bad_responses: [],
  };
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  const browser = await chromium.launch({ headless: true, channel: "chromium", args: metal });
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
    deviceScaleFactor: 2,
  });
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  const setThrottle = await attachWorkerThrottling(cdp);

  page.on("console", (m) => {
    if (m.type() === "error") rep.console_errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => rep.console_errors.push("pageerror: " + String(e).slice(0, 300)));
  page.on("requestfailed", (r) => rep.failed_requests.push(r.url().slice(0, 200)));
  page.on("response", (r) => {
    if (r.status() >= 400) rep.bad_responses.push(r.status() + " " + r.url().slice(0, 200));
  });

  const t0 = Date.now();
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
  rep.renderer = await page.evaluate(() => {
    const g = document.createElement("canvas").getContext("webgl2");
    if (!g) return null;
    const e = g.getExtension("WEBGL_debug_renderer_info");
    return e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : g.getParameter(g.RENDERER);
  });
  try {
    await page.waitForFunction(
      () => window.__squishy && window.__squishy.connectionState === "ready",
      null,
      { timeout: 60000 }
    );
  } catch (err) {
    const diag = await page.evaluate(() => ({
      hasSquishy: Boolean(window.__squishy),
      conn: window.__squishy && window.__squishy.connectionState,
      fatal: window.__squishyPreview && window.__squishyPreview.fatal,
      loadingDetail: document.getElementById("loading-detail") && document.getElementById("loading-detail").textContent,
      squishyErrors: window.__squishy && window.__squishy.consoleErrors,
    })).catch(() => null);
    throw new Error(
      `Ready wait failed: ${err.message} | console=${JSON.stringify(rep.console_errors)} | failed=${JSON.stringify(rep.failed_requests)} | bad=${JSON.stringify(rep.bad_responses)} | diag=${JSON.stringify(diag)}`
    );
  }
  rep.ready_wall_ms = Date.now() - t0;
  await page.waitForTimeout(1500);

  // 1. Finger play FIRST (before any button clicks so audio starts strictly locked):
  //    audio unlock on first touch, fat-finger grab, multi-touch grab protection,
  //    strong flick throw, Ball tap-to-throw hit on Boop, and clean background/resume.
  const audioBefore = await page.evaluate(() => window.__squishy.getAudioStatus());
  const b0 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
  const fingerRep = {
    audio_locked_before_touch: !audioBefore.unlocked,
    bounds_before: b0 ? { cx: Math.round(b0.cx), cy: Math.round(b0.cy), maxX: Math.round(b0.maxX) } : null,
  };

  if (b0) {
    // Touch 20 px outside Boop's right silhouette to prove fat-finger forgiveness
    const tx1 = Math.min(375, Math.round(b0.maxX + 20));
    const ty1 = Math.round(b0.cy);
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: tx1, y: ty1, id: 1 }],
    });
    await page.waitForTimeout(220);

    const afterDown = await page.evaluate(() => ({
      audio: window.__squishy.getAudioStatus(),
      metrics: window.__squishy.getMetrics(),
    }));
    fingerRep.audio_unlocked_on_first_touch = Boolean(afterDown.audio && afterDown.audio.unlocked);
    fingerRep.fat_finger_grabbed = Boolean(
      afterDown.metrics &&
        (afterDown.metrics.markersCount > 0 ||
          (afterDown.metrics.bodies[0] && (afterDown.metrics.bodies[0].flags & 1) !== 0))
    );

    // Put a second finger down on empty space, move it, and lift Finger 2 (keeping Finger 1 held).
    // In Chromium CDP Input.dispatchTouchEvent, touchEnd lists the released touch point(s).
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [
        { x: tx1, y: ty1, id: 1 },
        { x: 60, y: 200, id: 2 },
      ],
    });
    await page.waitForTimeout(80);
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [
        { x: tx1, y: ty1 - 15, id: 1 },
        { x: 95, y: 240, id: 2 },
      ],
    });
    await page.waitForTimeout(80);
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [{ x: 95, y: 240, id: 2 }],
    });
    await page.waitForTimeout(100);

    const afterSecondFinger = await page.evaluate(() => window.__squishy.getMetrics());
    fingerRep.second_finger_kept_grab = Boolean(
      afterSecondFinger &&
        (afterSecondFinger.markersCount > 0 ||
          (afterSecondFinger.bodies[0] && (afterSecondFinger.bodies[0].flags & 1) !== 0))
    );

    // Quick strong upward-left flick and release of Finger 1
    const flickPts = [
      [tx1 - 15, ty1 - 45],
      [tx1 - 45, ty1 - 105],
      [tx1 - 95, ty1 - 180],
      [tx1 - 150, ty1 - 245],
    ];
    for (const [fx, fy] of flickPts) {
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchMove",
        touchPoints: [{ x: Math.max(10, fx), y: Math.max(80, fy), id: 1 }],
      });
      await page.waitForTimeout(18);
    }
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [{ x: Math.max(10, tx1 - 150), y: Math.max(80, ty1 - 245), id: 1 }],
    });
    let maxCoreSpeed = 0;
    let maxDisp = 0;
    for (let i = 0; i < 12; i++) {
      await page.waitForTimeout(45);
      const snap = await page.evaluate(() => ({
        b: window.__squishy.getBodyScreenBounds(0),
        m: window.__squishy.getMetrics(),
      }));
      if (snap.m && snap.m.bodies[0]) {
        maxCoreSpeed = Math.max(maxCoreSpeed, snap.m.bodies[0].core_speed || 0);
      }
      if (snap.b) {
        maxDisp = Math.max(maxDisp, Math.hypot(snap.b.cx - b0.cx, snap.b.cy - b0.cy));
      }
    }
    fingerRep.flick_max_core_speed = Number(maxCoreSpeed.toFixed(2));
    fingerRep.flick_max_disp_px = Math.round(maxDisp);

    // Prop tap-to-throw test: select Ball (tool 3), tap on Boop, verify hint + ball hits Boop
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset" }));
    await page.waitForTimeout(350);
    await page.evaluate(() => window.__squishy.selectTool(3));
    await page.waitForTimeout(120);
    const hintText = await page.evaluate(() => {
      const el = document.getElementById("tool-hint-pill");
      return el && !el.classList.contains("hidden") ? el.textContent : "";
    });
    const bBall = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    const eventsBefore = await page.evaluate(() => window.__squishy.getMetrics().eventsCount);
    if (bBall) {
      const bx = Math.round(bBall.cx);
      const by = Math.round(bBall.cy);
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchStart",
        touchPoints: [{ x: bx, y: by, id: 3 }],
      });
      await page.waitForTimeout(60);
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchEnd",
        touchPoints: [{ x: bx, y: by, id: 3 }],
      });
      await page.waitForTimeout(550);
    }
    const afterBall = await page.evaluate(() => ({
      m: window.__squishy.getMetrics(),
      b: window.__squishy.getBodyScreenBounds(0),
    }));
    fingerRep.prop_hint_text = hintText;
    fingerRep.prop_tap_spawned = Boolean(afterBall.m && afterBall.m.propsCount >= 1);
    fingerRep.prop_tap_hit_boop = Boolean(
      afterBall.m &&
        afterBall.m.eventsCount > eventsBefore &&
        afterBall.m.bodies[0] &&
        (afterBall.m.bodies[0].core_speed > 0.1 ||
          (bBall && afterBall.b && Math.hypot(afterBall.b.cx - bBall.cx, afterBall.b.cy - bBall.cy) > 3))
    );

    // Switch back to Grab and test clean background / resume
    await page.evaluate(() => window.__squishy.selectTool(0));
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset" }));
    await page.waitForTimeout(300);
    const bRes = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    if (bRes) {
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchStart",
        touchPoints: [{ x: Math.round(bRes.cx), y: Math.round(bRes.cy), id: 4 }],
      });
      await page.waitForTimeout(160);
    }
    // Simulate backgrounding page for 1.2 s while grab is active, then returning
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { value: true, configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await page.waitForTimeout(150);
    const snapsWhileHiddenStart = await page.evaluate(() => window.__squishy.getMetrics().snapshotsReceived);
    await page.waitForTimeout(1050);
    const snapsWhileHiddenEnd = await page.evaluate(() => window.__squishy.getMetrics().snapshotsReceived);
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { value: false, configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await page.waitForTimeout(300);
    const afterResume = await page.evaluate(() => ({
      conn: window.__squishy.connectionState,
      m: window.__squishy.getMetrics(),
    }));
    fingerRep.resume_no_stuck_grab = Boolean(
      afterResume.m &&
        afterResume.m.markersCount === 0 &&
        (!afterResume.m.bodies[0] || (afterResume.m.bodies[0].flags & 1) === 0)
    );
    fingerRep.resume_connection_ready = afterResume.conn === "ready";
    fingerRep.hidden_snapshots_delta = snapsWhileHiddenEnd - snapsWhileHiddenStart;
    fingerRep.resume_snapshots_300ms = afterResume.m.snapshotsReceived - snapsWhileHiddenEnd;
  }
  rep.finger_play = fingerRep;

  // 2. Reset cleanly and verify layout across all three required viewports
  await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset" }));
  await page.waitForTimeout(400);
  rep.layouts = [];
  rep.layouts.push(await inspectLayout(page, "phone_portrait", 390, 844, "phone_390x844.png"));
  rep.layouts.push(await inspectLayout(page, "phone_landscape", 844, 390, "phone_844x390.png"));
  rep.layouts.push(await inspectLayout(page, "tablet_portrait", 768, 1024, "tablet_768x1024.png"));

  // Return to phone portrait 390x844 for CPU slowdown measurements
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => window.dispatchEvent(new Event("resize")));
  await page.waitForTimeout(350);

  // 3. CPU slowdown measurements:
  //    CDP Emulation.setCPUThrottlingRate throttles the page main thread at 1x, 4x, 6x;
  //    worker_slowdown mirrors the same slowdown inside the dedicated Web Worker
  //    (plus a 12x severe-slow-phone stress point to exercise tier 2 / 30 Hz + 20 Hz real-time).
  rep.throttle = [];
  for (const [cdpRate, workerRate] of [
    [1, 1],
    [4, 4],
    [6, 6],
    [6, 12],
  ]) {
    rep.throttle.push(await measureAtThrottle(page, setThrottle, cdpRate, 6, workerRate));
  }
  await page.evaluate(() => window.__squishyPreview?.setWorkerSlowdown?.(1));
  await setThrottle(1);
  await browser.close();
  return rep;
}

async function runWebKitIPhone(url) {
  const rep = {
    engine: "webkit",
    available: false,
    console_errors: [],
    failed_requests: [],
    bad_responses: [],
  };
  let browser;
  try {
    browser = await webkit.launch({ headless: true });
  } catch (err) {
    rep.error = String(err && err.message ? err.message : err).slice(0, 300);
    return rep;
  }
  rep.available = true;
  try {
    const iphone = devices["iPhone 13"] || {
      viewport: { width: 390, height: 844 },
      hasTouch: true,
      isMobile: true,
      deviceScaleFactor: 3,
    };
    const context = await browser.newContext({ ...iphone });
    const page = await context.newPage();
    page.on("console", (m) => {
      if (m.type() === "error") rep.console_errors.push(m.text().slice(0, 300));
    });
    page.on("pageerror", (e) => rep.console_errors.push("pageerror: " + String(e).slice(0, 300)));
    page.on("requestfailed", (r) => rep.failed_requests.push(r.url().slice(0, 200)));
    page.on("response", (r) => {
      if (r.status() >= 400) rep.bad_responses.push(r.status() + " " + r.url().slice(0, 200));
    });

    const t0 = Date.now();
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.waitForFunction(
      () => window.__squishy && window.__squishy.connectionState === "ready",
      null,
      { timeout: 240000 }
    );
    rep.ready_wall_ms = Date.now() - t0;
    await page.waitForTimeout(2000);

    rep.layout_390x844 = await inspectLayout(page, "webkit_iphone", 390, 844, "webkit_iphone.png");

    // Tap Boop to test touch + audio unlock in WebKit
    const b0 = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    if (b0) {
      await page.touchscreen.tap(Math.round(b0.cx), Math.round(b0.cy));
      await page.waitForTimeout(250);
      rep.audio_after_tap = await page.evaluate(() => window.__squishy.getAudioStatus());
    }

    // Sample worker perf & rAF frame times for 5 s
    await page.evaluate(() => {
      window.__iv = [];
      let last = performance.now();
      const step = (t) => {
        window.__iv.push(t - last);
        last = t;
        requestAnimationFrame(step);
      };
      requestAnimationFrame((t) => {
        last = t;
        requestAnimationFrame(step);
      });
    });
    await page.waitForTimeout(5000);
    const wk = await page.evaluate(() => ({
      iv: (window.__iv || []).slice(3),
      perf: ((window.__squishyPreview && window.__squishyPreview.perfHistory) || []).slice(-5),
    }));
    const sorted = wk.iv.slice().sort((a, b) => a - b);
    rep.frames = {
      n: sorted.length,
      p50_ms: sorted.length ? Number(pct(sorted, 0.5).toFixed(2)) : null,
      p95_ms: sorted.length ? Number(pct(sorted, 0.95).toFixed(2)) : null,
    };
    rep.worker_last = wk.perf[wk.perf.length - 1] || null;
  } catch (err) {
    rep.run_error = String(err && err.stack ? err.stack : err).slice(0, 400);
  } finally {
    await browser.close();
  }
  return rep;
}

(async () => {
  if (!fs.existsSync(path.join(DIST_DIR, "index.html"))) {
    throw new Error(`Built preview not found at ${DIST_DIR}`);
  }
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const { server, url } = await startStaticServer(DIST_DIR);
  try {
    const chromiumRep = await runChromiumPhone(url);
    const webkitRep = await runWebKitIPhone(url);
    const summary = { url, chromium: chromiumRep, webkit: webkitRep };
    fs.writeFileSync(OUT_FILE, JSON.stringify(summary, null, 2));
    console.log(
      JSON.stringify(
        {
          chromium_ready_ms: chromiumRep.ready_wall_ms,
          chromium_renderer: chromiumRep.renderer,
          chromium_errors: chromiumRep.console_errors.length,
          layouts: chromiumRep.layouts.map((l) => ({
            label: l.label,
            overlaps: l.overlaps,
            minBtn: [l.minBtnW, l.minBtnH],
            smallBtns: l.smallButtons.length,
            settingsScrolls: l.settings && l.settings.scrolled,
            labelVisible: l.labelVisible,
          })),
          finger: chromiumRep.finger_play,
          throttle: chromiumRep.throttle,
          webkit_available: webkitRep.available,
          webkit_error: webkitRep.error || webkitRep.run_error || null,
          webkit_worker: webkitRep.worker_last,
          webkit_frames: webkitRep.frames || null,
          webkit_errors: webkitRep.console_errors.length,
        },
        null,
        2
      )
    );
  } finally {
    server.close();
  }
})().catch((err) => {
  console.error(String(err && err.stack ? err.stack : err));
  process.exit(1);
});
