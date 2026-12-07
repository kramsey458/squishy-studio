// Browser check of the progress ramp HUD in the BUILT static web preview (gates R7 and R9, docs/GAME.md).
//
// Runs on a helper computer via scripts/mac_job.py:
//   node tests/tools_mac/jobs/ramp_hud.cjs --dir dist/preview --out out/ramp_hud.json
//   node tests/tools_mac/jobs/ramp_hud.cjs --dir dist/preview_base --out out/ramp_base.json --baseline
//
// At 390x844 (touch), 844x390 (touch) and 1280x720 (mouse) it measures:
// - the top and bottom bars, with the same function as controls_phone.cjs (gate N there);
// - the next steps on screen with no tap: each row, its text and its bar;
// - the size of every touch target of the money interface (44 px or more);
// - console errors, and the camera state before and after rewards (it must not change);
// - the time from the first fling to the first reward.
// It saves screenshots for a blind reader (gate R9): the HUD at start, a reward pop, after the first unlock,
// a rank up, the goals, the record book, the shop, a locked tool, Sandbox. With --baseline it measures the
// bars and takes the start and shop screenshots only (the build before the ramp).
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
const OUT_FILE = path.resolve(arg("--out", "out/ramp_hud.json"));
const OUT_DIR = path.dirname(OUT_FILE);
const SHOT_DIR = path.resolve(arg("--shots", path.join(OUT_DIR, "ramp_shots")));
const BASELINE = process.argv.includes("--baseline");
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
        res.writeHead(200, {
          "Content-Type": MIME[path.extname(filePath).toLowerCase()] || "application/octet-stream",
          "Cache-Control": "no-cache",
        });
        res.end(data);
      });
    });
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      resolve({ server, url: `http://127.0.0.1:${server.address().port}${MOUNT_PREFIX}` });
    });
  });
}

async function waitReady(page) {
  await page.waitForFunction(
    () => window.__squishy && window.__squishy.connectionState === "ready" && window.__squishy.getBodyScreenBounds(0),
    null,
    { timeout: 90000 },
  );
  await page.waitForFunction(() => window.__squishyEconomy && window.__squishyEconomy.model.data, null, {
    timeout: 30000,
  });
  await page.waitForTimeout(700);
  await page.evaluate(() => {
    const skip = document.getElementById("btn-guide-skip");
    if (skip && !document.getElementById("first-play-guide")?.classList.contains("hidden")) skip.click();
  });
  await page.waitForTimeout(300);
}

// The same measure as tests/tools_mac/jobs/controls_phone.cjs (measureBarHeight).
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
    return {
      viewport: `${vw}x${vh}`,
      topPx: Math.round(top),
      bottomPx: Math.round(vh - bottom),
      totalBarPx: Math.round(top + (vh - bottom)),
    };
  });
}

// What the money interface shows with no tap: the next steps, their bars, and the touch targets.
// A touch target must be 44 px or more. With a mouse, 24 px or more (WCAG 2.2, 2.5.8).
async function rampView(p) {
  return p.evaluate(() => {
    const coarse = matchMedia("(pointer:coarse)").matches;
    const minPx = coarse ? 44 : 24;
    const vis = (el) => {
      if (!el) return false;
      const s = getComputedStyle(el);
      if (s.display === "none" || s.visibility === "hidden" || Number(s.opacity) < 0.05) return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
    };
    const rect = (el) => {
      const r = el.getBoundingClientRect();
      return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
    };
    const rows = Array.from(document.querySelectorAll(".ramp-step")).filter(vis).map((el) => {
      const bar = el.querySelector(".ramp-bar i");
      const track = el.querySelector(".ramp-bar");
      return {
        kind: el.dataset.kind || "",
        text: (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim(),
        bar_visible: Boolean(track && vis(track)),
        bar_fill: bar && track ? Math.round((bar.getBoundingClientRect().width / Math.max(1, track.getBoundingClientRect().width)) * 100) : null,
        rect: rect(el),
        clipped: el.scrollWidth > el.clientWidth + 1,
      };
    });
    const targets = Array.from(
      document.querySelectorAll(".econ-card button, .ramp-strip button, .econ-panel button, .econ-panel li[role=button]"),
    )
      .filter(vis)
      .map((el) => ({ text: (el.textContent || "").trim().slice(0, 40), ...rect(el) }));
    const small = targets.filter((t) => t.w < minPx || t.h < minPx);
    const boop = window.__squishy.getBodyScreenBounds(0);
    const overlapsBoop = (el) => {
      if (!el || !vis(el) || !boop) return false;
      const r = el.getBoundingClientRect();
      return r.left < boop.maxX && r.right > boop.minX && r.top < boop.maxY && r.bottom > boop.minY;
    };
    return {
      strip_visible: vis(document.querySelector(".ramp-strip")),
      rows,
      money_text: document.querySelector(".econ-money")?.textContent || "",
      targets_total: targets.length,
      target_min_px: minPx,
      targets_under_44: small,
      strip_over_boop: overlapsBoop(document.querySelector(".ramp-strip")),
      panel_over_boop: overlapsBoop(document.querySelector(".econ-panel")),
      boop: boop ? { cx: Math.round(boop.cx), cy: Math.round(boop.cy), w: Math.round(boop.maxX - boop.minX), h: Math.round(boop.maxY - boop.minY) } : null,
      doc_width: document.documentElement.scrollWidth,
      view_width: innerWidth,
    };
  });
}

async function camState(p) {
  return p.evaluate(() => window.__squishy.getCameraState());
}

function camSame(a, b) {
  if (!a || !b) return false;
  const nums = (c) => [...c.pos, ...c.target, c.radius, c.theta, c.phi, c.fov];
  const x = nums(a);
  const y = nums(b);
  return x.every((v, i) => Math.abs(v - y[i]) < 1e-9);
}

async function fling(page, dx, dy, touch) {
  const b = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
  if (!b) return false;
  if (touch) {
    const client = await page.context().newCDPSession(page);
    const pts = [];
    for (let k = 0; k <= 6; k++) pts.push({ x: b.cx + (dx * k) / 6, y: b.cy + (dy * k) / 6 });
    await client.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: pts[0].x, y: pts[0].y, id: 1 }] });
    await page.waitForTimeout(60);
    for (let k = 1; k < pts.length; k++) {
      await client.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: pts[k].x, y: pts[k].y, id: 1 }] });
      await page.waitForTimeout(16);
    }
    await client.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await client.detach();
    return true;
  }
  await page.mouse.move(b.cx, b.cy);
  await page.mouse.down();
  for (let k = 1; k <= 6; k++) {
    await page.mouse.move(b.cx + (dx * k) / 6, b.cy + (dy * k) / 6);
    await page.waitForTimeout(16);
  }
  await page.mouse.up();
  return true;
}

async function tap(page, selector, touch) {
  const r = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    // A tool far along the tool bar is off the screen on a phone: scroll it in first, as a player does.
    el.scrollIntoView({ block: "nearest", inline: "nearest" });
    const b = el.getBoundingClientRect();
    return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
  }, selector);
  if (!r) return false;
  if (touch) await page.touchscreen.tap(r.x, r.y);
  else await page.mouse.click(r.x, r.y);
  return true;
}

async function importSave(page, blob) {
  await page.evaluate((b) => window.__squishyEconomy.importText(JSON.stringify(b)), blob);
  await page.waitForTimeout(900);
}

async function openTab(page, key, touch) {
  const open = await page.evaluate(() => !document.querySelector(".econ-panel")?.hidden);
  if (!open) await tap(page, ".econ-more", touch);
  await page.waitForTimeout(150);
  await tap(page, `.econ-tabs button[data-tab="${key}"]`, touch);
  await page.waitForTimeout(250);
}

async function closePanel(page, touch) {
  const open = await page.evaluate(() => !document.querySelector(".econ-panel")?.hidden);
  if (open) await tap(page, ".econ-close", touch);
  await page.waitForTimeout(150);
}

async function runViewport(browser, url, vp, rep) {
  const touch = vp.touch;
  const ctx = await browser.newContext({
    viewport: { width: vp.w, height: vp.h },
    hasTouch: touch,
    isMobile: touch,
    deviceScaleFactor: touch ? 2 : 1,
  });
  const page = await ctx.newPage();
  const out = { viewport: vp.label, errors: [] };
  page.on("console", (m) => {
    if (m.type() === "error") out.errors.push(m.text().slice(0, 240));
  });
  page.on("pageerror", (e) => out.errors.push("pageerror: " + String(e).slice(0, 240)));
  const shot = async (name) => {
    fs.mkdirSync(SHOT_DIR, { recursive: true });
    const file = path.join(SHOT_DIR, `${vp.label}_${name}.png`);
    await page.screenshot({ path: file });
    (out.shots = out.shots || []).push(path.basename(file));
  };
  try {
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
    await waitReady(page);
    out.bars = await measureBarHeight(page);
    out.start = await rampView(page);
    await shot("01_start");
    if (BASELINE) {
      await tap(page, ".econ-more", touch);
      await page.waitForTimeout(300);
      await shot("02_shop");
      return out;
    }
    await page.evaluate(() => {
      window.__rampLog = [];
      window.__squishyEconomy.onReward((r) =>
        window.__rampLog.push({ t: performance.now(), c: r.amountCents, size: r.size, kind: r.kind }),
      );
    });
    const cam0 = await camState(page);

    // First reward: from the start of the first fling.
    const t0 = await page.evaluate(() => performance.now());
    await fling(page, vp.w * 0.28, -vp.h * 0.16, touch);
    let firstMs = null;
    for (let k = 0; k < 60 && firstMs === null; k++) {
      await page.waitForTimeout(100);
      firstMs = await page.evaluate((t) => {
        const r = window.__rampLog[0];
        return r ? Math.round(r.t - t) : null;
      }, t0);
    }
    out.first_reward_ms = firstMs;
    // A pop on screen
    let popShot = false;
    for (let i = 0; i < 3; i++) {
      await fling(page, (i % 2 ? -1 : 1) * vp.w * 0.3, -vp.h * 0.18, touch);
      for (let k = 0; k < 25; k++) {
        await page.waitForTimeout(60);
        const n = await page.evaluate(
          () => Array.from(document.querySelectorAll(".econ-pop")).filter((p) => Number(getComputedStyle(p).opacity) > 0.6).length,
        );
        if (n && !popShot) {
          popShot = true;
          await shot("02_pop");
          out.pops = await page.evaluate(() =>
            Array.from(document.querySelectorAll(".econ-pop"))
              .filter((p) => Number(getComputedStyle(p).opacity) > 0.3)
              .map((p) => p.innerText.replace(/\s+/g, " ").trim()),
          );
        }
      }
    }
    out.after_play = await rampView(page);

    // The first unlock: a save with just enough money, then two taps on the next step.
    await importSave(page, { format: "squishy-economy", v: 1, money_cents: 5500, earned_cents: 5500 });
    out.before_unlock = await rampView(page);
    await shot("03_can_buy");
    await tap(page, ".ramp-next", touch);
    await page.waitForTimeout(250);
    out.buy_ask = await rampView(page);
    await tap(page, ".ramp-next", touch);
    await page.waitForTimeout(1200);
    out.after_unlock = await rampView(page);
    await shot("04_after_first_unlock");

    // A rank up: a save just under the next rank, then a fling.
    const rank = await page.evaluate(() => window.__squishyEconomy.model.ramp()?.rank || null);
    out.rank_before = rank;
    if (rank && Number.isFinite(rank.next_at)) {
      const save = await page.evaluate(() => window.__squishyEconomy.model.saveBlob());
      const blob = JSON.parse(JSON.stringify(save));
      blob.ramp = blob.ramp || {};
      blob.ramp.push = Math.max(0, rank.next_at - 0.5);
      await importSave(page, blob);
      let ranked = false;
      for (let i = 0; i < 4 && !ranked; i++) {
        await fling(page, (i % 2 ? -1 : 1) * vp.w * 0.3, -vp.h * 0.2, touch);
        for (let k = 0; k < 20 && !ranked; k++) {
          await page.waitForTimeout(80);
          ranked = await page.evaluate(() => Boolean(document.querySelector(".ramp-cheer:not([hidden])")));
        }
      }
      out.rank_cheer = ranked;
      if (ranked) await shot("05_rank_up");
      out.rank_after = await page.evaluate(() => window.__squishyEconomy.model.ramp()?.rank || null);
    }

    // Goals, record book, shop
    await openTab(page, "goals", touch);
    out.goals_panel = await rampView(page);
    await shot("06_goals");
    await openTab(page, "book", touch);
    out.book_panel = await rampView(page);
    await shot("07_record_book");
    await openTab(page, "shop", touch);
    out.shop_panel = await rampView(page);
    await shot("08_shop");
    out.shop_marks = await page.evaluate(() =>
      Array.from(document.querySelectorAll(".econ-panel .econ-list li")).map((li) => li.innerText.replace(/\s+/g, " ").trim()).slice(0, 30),
    );
    await closePanel(page, touch);

    // A locked tool: the message shows once, in one place.
    const lockedId = await page.evaluate(() => document.querySelector('.tool-btn[data-locked="1"]')?.dataset.toolId || null);
    if (lockedId !== null) {
      await tap(page, `.tool-btn[data-tool-id="${lockedId}"]`, touch);
      await page.waitForTimeout(350);
      out.locked_tap = await page.evaluate(() => {
        const texts = [];
        for (const el of document.querySelectorAll("body *")) {
          if (el.children.length) continue;
          const s = getComputedStyle(el);
          if (s.display === "none" || s.visibility === "hidden" || Number(s.opacity) < 0.3) continue;
          const t = (el.textContent || "").trim();
          if (/more\b/i.test(t) && /\$/.test(t)) {
            const r = el.getBoundingClientRect();
            if (r.width > 0) texts.push({ t: t.slice(0, 80), clipped: el.scrollWidth > el.clientWidth + 1 });
          }
        }
        return texts;
      });
      await shot("09_locked_tool");
      await page.waitForTimeout(3500);
    }

    // Sandbox
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: true }));
    await page.waitForTimeout(600);
    out.sandbox = await rampView(page);
    await shot("10_sandbox");
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "set_sandbox", on: false }));
    await page.waitForTimeout(600);

    const cam1 = await camState(page);
    out.camera_unchanged = camSame(cam0, cam1);
    out.rewards_seen = await page.evaluate(() => window.__rampLog.length);
    out.sizes_seen = await page.evaluate(() => Array.from(new Set(window.__rampLog.map((r) => `${r.kind}:${r.size}`))));
  } catch (err) {
    out.run_error = String(err && err.stack ? err.stack : err).slice(0, 600);
  } finally {
    await ctx.close();
  }
  return out;
}

(async () => {
  if (!fs.existsSync(path.join(DIST_DIR, "index.html"))) throw new Error(`Built preview not found at ${DIST_DIR}`);
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const { server, url } = await startStaticServer(DIST_DIR);
  const rep = { url, baseline: BASELINE, viewports: {} };
  const browser = await chromium.launch({
    headless: true,
    channel: "chromium",
    args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"],
  });
  try {
    const vps = [
      { label: "phone_390x844", w: 390, h: 844, touch: true },
      { label: "phone_844x390", w: 844, h: 390, touch: true },
      { label: "desktop_1280x720", w: 1280, h: 720, touch: false },
    ];
    for (const vp of vps) rep.viewports[vp.label] = await runViewport(browser, url, vp, rep);
  } finally {
    await browser.close();
    server.close();
  }
  fs.writeFileSync(OUT_FILE, JSON.stringify(rep, null, 2));
  const brief = {};
  for (const [k, v] of Object.entries(rep.viewports)) {
    brief[k] = {
      bars: v.bars && v.bars.totalBarPx,
      errors: v.errors.length,
      run_error: v.run_error || null,
      strip: v.start && v.start.strip_visible,
      rows: v.start && v.start.rows.map((r) => `${r.kind}: ${r.text} [${r.bar_fill}%]`),
      under_44: v.start && v.start.targets_under_44.length,
      first_reward_ms: v.first_reward_ms,
      camera_unchanged: v.camera_unchanged,
      rank_cheer: v.rank_cheer,
    };
  }
  console.log(JSON.stringify(brief, null, 2));
})().catch((err) => {
  console.error(String(err && err.stack ? err.stack : err));
  process.exit(1);
});
