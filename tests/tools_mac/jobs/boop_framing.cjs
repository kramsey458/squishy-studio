// Still-camera framing check of the BUILT web preview: a job for a helper computer (scripts/mac_job.py).
//
//   node tests/tools_mac/jobs/boop_framing.cjs --dir dist/preview --out out
//
// It serves the folder at --dir under /squishy-studio/ and opens it in Playwright's Chromium with the real GPU.
// Two pages: a desktop page (1280x720, 1920x1080, 2560x1080) and a phone page with touch (390x844, 844x390,
// 768x1024). Default settings: still camera, no camera shake.
//
// For each of the six sizes (before play):
//   - the safe area that the page measured, the fit, and the 8 room corners projected with the live camera:
//     each must be inside the safe area with a margin of 8 px or more (gate A, live),
//   - Boop's standing height on screen as a fraction of the viewport height (gate D).
// At 1280x720 and 390x844 (gates B and C):
//   - a hard throw to the left wall, the right wall, the back wall and the ceiling. After each throw, every
//     100 ms for 4 s: window.__squishy.getBodyScreenBounds(0) must be inside the safe area that the HUD leaves
//     at that moment (measured live),
//   - the camera world matrix, sampled on every animation frame during the throws: largest element change.
// Also the same throws at 844x390, and (390x844) the zoom-out limit: at the largest zoom-out radius the 8 room
// corners must still be inside the safe area.
// Then (1280x720): the edge arrow and the "Find Boop" button after a zoom by hand, and camera shake on top.
// Console errors are counted for each page (gate F).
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
const OUT = path.resolve(arg("--out", "out"));
const MOUNT = "/squishy-studio/";
const MIME = {
  ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8", ".py": "text/plain; charset=utf-8",
  ".bin": "application/octet-stream", ".npz": "application/octet-stream", ".svg": "image/svg+xml",
  ".png": "image/png", ".wasm": "application/wasm",
};

function serve(root) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const u = decodeURIComponent((req.url || "/").split("?")[0]);
      if (!u.startsWith(MOUNT)) { res.writeHead(404); res.end(); return; }
      let rel = u.slice(MOUNT.length);
      if (!rel || rel.endsWith("/")) rel += "index.html";
      const file = path.resolve(root, rel);
      if (!file.startsWith(root + path.sep)) { res.writeHead(403); res.end(); return; }
      fs.readFile(file, (err, data) => {
        if (err) { res.writeHead(404); res.end(); return; }
        res.writeHead(200, { "Content-Type": MIME[path.extname(file).toLowerCase()] || "application/octet-stream",
          "Cache-Control": "no-cache" });
        res.end(data);
      });
    });
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => resolve({ server, url: `http://127.0.0.1:${server.address().port}${MOUNT}` }));
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const round = (v, d = 2) => (Number.isFinite(v) ? Number(v.toFixed(d)) : v);

async function openPage(browser, url, opts, rep) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  page.on("console", (m) => { if (m.type() === "error") rep.console_errors.push(m.text().slice(0, 300)); });
  page.on("pageerror", (e) => rep.console_errors.push("pageerror: " + String(e).slice(0, 300)));
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 90000 });
  await page.waitForFunction(() => window.__squishy && window.__squishy.connectionState === "ready" && window.__squishyView,
    null, { timeout: 240000 });
  await page.waitForFunction(() => window.__squishy.getBodyScreenBounds(0) !== null, null, { timeout: 60000 });
  await sleep(2500);
  return { ctx, page };
}

async function setSize(page, w, h) {
  await page.setViewportSize({ width: w, height: h });
  await page.evaluate(() => window.dispatchEvent(new Event("resize")));
  await sleep(600);
}

// Gate A (live) and gate D at one size, before play.
async function layout(page, label, w, h) {
  await setSize(page, w, h);
  const r = await page.evaluate(() => {
    const v = window.__squishyView;
    const st = v.getState();
    const safe = v.measureSafeArea();
    const corners = v.projectRoomCorners();
    let minMargin = Infinity;
    for (const c of corners) {
      minMargin = Math.min(minMargin, c.x - safe.left, safe.right - c.x, c.y - safe.top, safe.bottom - c.y);
    }
    const b = window.__squishy.getBodyScreenBounds(0);
    return { st, safe, corners, minMargin, boop: b ? { minX: b.minX, maxX: b.maxX, minY: b.minY, maxY: b.maxY } : null,
      world: v.getBodyWorldBox(0) };
  });
  const standPx = r.boop ? r.boop.maxY - r.boop.minY : null;
  await page.screenshot({ path: path.join(OUT, `frame_${w}x${h}.png`) });
  return {
    label, width: w, height: h,
    safe: { left: round(r.safe.left), top: round(r.safe.top), right: round(r.safe.right), bottom: round(r.safe.bottom) },
    fit: r.st.fit ? { pos: r.st.fit.pos.map((x) => round(x, 3)), target: r.st.fit.target.map((x) => round(x, 3)),
      fovDeg: r.st.fit.fovDeg, pitchDeg: r.st.fit.pitchDeg, binding: r.st.fit.binding,
      modelBoopFrac: round(r.st.fit.boopFrac, 4), boopFracBound: round(r.st.fit.boopFracBound, 4) } : null,
    mode: r.st.mode,
    corner_min_margin_px: round(r.minMargin),
    gate_a_live: r.minMargin >= 8,
    boop_stand_px: round(standPx),
    boop_stand_frac: standPx === null ? null : round(standPx / h, 4),
    gate_d: standPx !== null && standPx / h >= 0.18,
    boop_world: r.world ? { min: r.world.min.map((x) => round(x, 3)), max: r.world.max.map((x) => round(x, 3)) } : null,
  };
}

async function startMatrixProbe(page) {
  await page.evaluate(() => {
    const v = window.__squishyView;
    const m0 = v.getCameraMatrices();
    const probe = { m0, maxWorld: 0, maxProj: 0, frames: 0, running: true };
    const tick = () => {
      if (!probe.running) return;
      const m = v.getCameraMatrices();
      for (let i = 0; i < 16; i++) {
        probe.maxWorld = Math.max(probe.maxWorld, Math.abs(m.world[i] - m0.world[i]));
        probe.maxProj = Math.max(probe.maxProj, Math.abs(m.projection[i] - m0.projection[i]));
      }
      probe.frames++;
      requestAnimationFrame(tick);
    };
    window.__frameProbe = probe;
    requestAnimationFrame(tick);
  });
}

async function stopMatrixProbe(page) {
  return page.evaluate(() => {
    const p = window.__frameProbe;
    p.running = false;
    return { frames: p.frames, max_world_change: p.maxWorld, max_projection_change: p.maxProj };
  });
}

async function boopAt(page) {
  return page.evaluate(() => {
    const b = window.__squishy.getBodyScreenBounds(0);
    if (!b) return null;
    const t = b.parts && b.parts.torso ? b.parts.torso : { x: b.cx, y: b.cy };
    return { x: t.x, y: t.y };
  });
}

async function settleBoop(page) {
  await page.evaluate(() => window.__squishy.sendCommand({ cmd: "reset" }));
  await sleep(2200);
}

// One hard throw. kind: left | right | back | ceiling
async function hardThrow(page, kind, w, h) {
  const p = await boopAt(page);
  if (!p) return false;
  const s = Math.min(w, h) / 720; // scale the gesture with the screen
  const clampX = (x) => Math.max(4, Math.min(w - 4, x));
  const clampY = (y) => Math.max(4, Math.min(h - 4, y));
  await page.mouse.move(p.x, p.y);
  await page.mouse.down();
  await sleep(120);
  if (kind === "left" || kind === "right") {
    const sgn = kind === "left" ? -1 : 1;
    await page.mouse.move(clampX(p.x - sgn * 90 * s), clampY(p.y - 50 * s), { steps: 6 });
    await sleep(60);
    await page.mouse.move(clampX(p.x + sgn * 260 * s), clampY(p.y - 80 * s), { steps: 2 });
    await page.mouse.move(clampX(p.x + sgn * 520 * s), clampY(p.y - 100 * s), { steps: 2 });
  } else if (kind === "ceiling") {
    await page.mouse.move(p.x, clampY(p.y + 30 * s), { steps: 5 });
    await sleep(60);
    await page.mouse.move(p.x, clampY(p.y - 260 * s), { steps: 2 });
    await page.mouse.move(p.x, clampY(p.y - 900 * s), { steps: 1 });
  } else {
    // back wall: lift, then push along the view axis with the wheel (depth offset, input.js)
    await page.mouse.move(p.x, clampY(p.y - 40 * s), { steps: 4 });
    await sleep(80);
    for (let i = 0; i < 24; i++) {
      await page.mouse.wheel(0, -120);
    }
  }
  await page.mouse.up();
  return true;
}

async function sampleAfterThrow(page, kind, w, h, shotName) {
  const samples = [];
  let worldExtreme = null;
  for (let i = 0; i < 40; i++) {
    await sleep(100);
    const r = await page.evaluate(() => {
      const b = window.__squishy.getBodyScreenBounds(0);
      const safe = window.__squishyView.measureSafeArea();
      const wb = window.__squishyView.getBodyWorldBox(0);
      return { b: b ? { minX: b.minX, maxX: b.maxX, minY: b.minY, maxY: b.maxY } : null, safe, wb };
    });
    if (i === 3 && shotName) await page.screenshot({ path: path.join(OUT, shotName) });
    if (!r.b) { samples.push({ t: (i + 1) * 100, missing: true }); continue; }
    const m = Math.min(r.b.minX - r.safe.left, r.safe.right - r.b.maxX, r.b.minY - r.safe.top, r.safe.bottom - r.b.maxY);
    samples.push({ t: (i + 1) * 100, margin: round(m), box: [round(r.b.minX), round(r.b.minY), round(r.b.maxX), round(r.b.maxY)] });
    if (r.wb) {
      if (!worldExtreme) worldExtreme = { min: r.wb.min.slice(), max: r.wb.max.slice() };
      for (let k = 0; k < 3; k++) {
        worldExtreme.min[k] = Math.min(worldExtreme.min[k], r.wb.min[k]);
        worldExtreme.max[k] = Math.max(worldExtreme.max[k], r.wb.max[k]);
      }
    }
  }
  const margins = samples.filter((x) => !x.missing).map((x) => x.margin);
  const minMargin = margins.length ? Math.min(...margins) : null;
  return {
    kind,
    samples: samples.length,
    missing: samples.filter((x) => x.missing).length,
    outside: samples.filter((x) => !x.missing && x.margin < 0).length,
    min_margin_px: minMargin,
    world_extreme: worldExtreme ? { min: worldExtreme.min.map((x) => round(x, 3)), max: worldExtreme.max.map((x) => round(x, 3)) } : null,
    worst: samples.filter((x) => !x.missing).sort((a, b) => a.margin - b.margin)[0] || null,
  };
}

async function throwsAt(page, label, w, h) {
  await setSize(page, w, h);
  const out = { label, width: w, height: h, throws: [] };
  await settleBoop(page);
  out.safe_before = await page.evaluate(() => window.__squishyView.measureSafeArea());
  await startMatrixProbe(page);
  for (const kind of ["left", "right", "back", "ceiling"]) {
    await settleBoop(page);
    const ok = await hardThrow(page, kind, w, h);
    const r = await sampleAfterThrow(page, kind, w, h, `throw_${w}x${h}_${kind}.png`);
    r.thrown = ok;
    out.throws.push(r);
  }
  out.camera = await stopMatrixProbe(page);
  out.safe_after = await page.evaluate(() => window.__squishyView.measureSafeArea());
  out.view_stats = await page.evaluate(() => window.__squishyView.getState().stats);
  out.gate_b = out.throws.every((t) => t.thrown && t.outside === 0 && t.missing === 0);
  out.gate_c = out.camera.max_world_change === 0;
  return out;
}

// The player's zoom-out limit: the whole room (8 corners) inside the safe area at the largest radius.
async function zoomOutCheck(page) {
  const r = await page.evaluate(() => {
    const v = window.__squishyView;
    const before = v.getState();
    v.zoomBy(1e6);
    const st = v.getState();
    const safe = v.measureSafeArea();
    let m = Infinity;
    for (const c of v.projectRoomCorners()) m = Math.min(m, c.x - safe.left, safe.right - c.x, c.y - safe.top, safe.bottom - c.y);
    v.resetToFit();
    return { fit_radius: before.orbitRadius, zoom_max: st.zoomMax, radius_at_max: st.orbitRadius, corner_min_margin_px: m };
  });
  await page.screenshot({ path: path.join(OUT, "zoom_out_390x844_after_reset.png") });
  r.room_inside = r.corner_min_margin_px >= 0;
  return r;
}

// Edge arrow + Find Boop after a zoom by hand (no input events), then camera shake on top of the fit.
async function findBoopCheck(page) {
  const res = {};
  await settleBoop(page);
  const fitM = await page.evaluate(() => window.__squishyView.getCameraMatrices());
  await page.evaluate(() => { window.__squishyView.zoomBy(-5000); window.__squishyView.orbitBy(0, -140); });
  await sleep(500);
  res.after_zoom = await page.evaluate(() => {
    const s = window.__squishyView.getState();
    return { arrowVisible: s.arrowVisible, findVisible: s.findVisible, boopBox: s.boopBox, safe: s.safe };
  });
  await sleep(3300);
  res.after_3s = await page.evaluate(() => {
    const s = window.__squishyView.getState();
    const btn = document.getElementById("btn-find-boop");
    const r = btn && !btn.hidden ? btn.getBoundingClientRect() : null;
    return { arrowVisible: s.arrowVisible, findVisible: s.findVisible, button: r ? { w: r.width, h: r.height, x: r.x, y: r.y } : null };
  });
  await page.screenshot({ path: path.join(OUT, "find_boop.png") });
  if (res.after_3s.findVisible) {
    await page.click("#btn-find-boop");
    await sleep(300);
  }
  res.after_click = await page.evaluate((m0) => {
    const s = window.__squishyView.getState();
    const m = window.__squishyView.getCameraMatrices();
    let d = 0;
    for (let i = 0; i < 16; i++) d = Math.max(d, Math.abs(m.world[i] - m0.world[i]), Math.abs(m.projection[i] - m0.projection[i]));
    return { mode: s.mode, arrowVisible: s.arrowVisible, findVisible: s.findVisible, max_change_vs_fit: d };
  }, fitM);

  // Camera shake opted in: it works on top of the fitted pose and returns to it.
  await page.evaluate(() => window.__squishy.setFeelSettings({ cameraShake: true, intensity: 1.0 }));
  await settleBoop(page);
  await startMatrixProbe(page);
  const thrown = await hardThrow(page, "left", 1280, 720);
  await sleep(4000);
  const shake = await stopMatrixProbe(page);
  const feel = await page.evaluate(() => window.__squishy.getFeelState());
  res.shake_on = {
    thrown,
    camera_shake_setting: feel.settings ? feel.settings.cameraShake : null,
    last_kick_magnitude: feel.lastKickMagnitude,
    max_world_change_during: shake.max_world_change,
    rest_change_vs_fit: await page.evaluate((m0) => {
      const m = window.__squishyView.getCameraMatrices();
      let d = 0;
      for (let i = 0; i < 16; i++) d = Math.max(d, Math.abs(m.world[i] - m0.world[i]));
      return d;
    }, fitM),
  };
  await page.evaluate(() => window.__squishy.setFeelSettings({ cameraShake: false }));
  return res;
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true });
  const { server, url } = await serve(DIST_DIR);
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  const browser = await chromium.launch({ headless: true, channel: "chromium", args: metal });
  const rep = { url, layouts: [], throws: [], desktop: { console_errors: [] }, phone: { console_errors: [] } };
  try {
    const desk = await openPage(browser, url, { viewport: { width: 1280, height: 720 } }, rep.desktop);
    rep.layouts.push(await layout(desk.page, "desktop", 1280, 720));
    rep.layouts.push(await layout(desk.page, "desktop_fullhd", 1920, 1080));
    rep.layouts.push(await layout(desk.page, "ultrawide", 2560, 1080));
    rep.throws.push(await throwsAt(desk.page, "desktop", 1280, 720));
    rep.find_boop = await findBoopCheck(desk.page);
    rep.desktop.app_errors = await desk.page.evaluate(() => window.__squishy.consoleErrors || []);
    await desk.ctx.close();

    const phone = await openPage(browser, url,
      { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 }, rep.phone);
    rep.layouts.push(await layout(phone.page, "phone_portrait", 390, 844));
    rep.layouts.push(await layout(phone.page, "phone_landscape", 844, 390));
    rep.layouts.push(await layout(phone.page, "tablet_portrait", 768, 1024));
    rep.throws.push(await throwsAt(phone.page, "phone_portrait", 390, 844));
    rep.zoom_out_390x844 = await zoomOutCheck(phone.page);
    rep.throws.push(await throwsAt(phone.page, "phone_landscape", 844, 390));
    rep.phone.app_errors = await phone.page.evaluate(() => window.__squishy.consoleErrors || []);
    await phone.ctx.close();
  } catch (e) {
    rep.error = String(e && e.stack ? e.stack : e).slice(0, 2000);
  }
  await browser.close();
  server.close();
  rep.summary = {
    gate_a_live: rep.layouts.map((l) => `${l.width}x${l.height}: ${l.corner_min_margin_px} px`),
    gate_b: rep.throws.map((t) => `${t.width}x${t.height}: ${t.gate_b ? "pass" : "FAIL"} (min margin ${Math.min(...t.throws.map((x) => x.min_margin_px))} px)`),
    gate_c: rep.throws.map((t) => `${t.width}x${t.height}: max world change ${t.camera.max_world_change} over ${t.camera.frames} frames`),
    gate_d: rep.layouts.map((l) => `${l.width}x${l.height}: ${(l.boop_stand_frac * 100).toFixed(1)}%`),
    gate_f: { desktop: rep.desktop.console_errors.length, phone: rep.phone.console_errors.length },
  };
  fs.writeFileSync(path.join(OUT, "boop_framing.json"), JSON.stringify(rep, null, 2));
  console.log(JSON.stringify(rep.summary, null, 2));
  if (rep.error) { console.error(rep.error); process.exit(1); }
}

// tests/tools_mac/jobs/room_follows_screen.cjs uses these helpers (the room follows the screen).
module.exports = {
  DIST_DIR, OUT, serve, sleep, round, openPage, setSize, layout, startMatrixProbe, stopMatrixProbe,
  boopAt, settleBoop, hardThrow, sampleAfterThrow, throwsAt,
};

if (require.main === module) main().catch((e) => { console.error(e); process.exit(1); });
