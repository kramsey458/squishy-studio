// Browser check of the force economy HUD in the BUILT static web preview.
//
// Runs on a helper computer via scripts/mac_job.py (--mac m6):
//   node tests/tools_mac/jobs/economy_hud.cjs --dir dist/preview --out out/economy_hud.json
//
// Checks: the money card appears, a fling earns money and shows pops, locked
// tools show a price, an imported save gives money, a second tap buys a tool,
// the save survives a page reload, the panel opens, the phone layout fits.
// Screenshots go next to the JSON report.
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
const OUT_FILE = path.resolve(arg("--out", "out/economy_hud.json"));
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
  await page.waitForFunction(() => window.__squishy && window.__squishy.connectionState === "ready", null, {
    timeout: 90000,
  });
  await page.waitForFunction(() => window.__squishyEconomy && window.__squishyEconomy.model.data, null, {
    timeout: 30000,
  });
}

async function econState(page) {
  return page.evaluate(() => {
    const e = window.__squishyEconomy;
    const card = document.querySelector(".econ-card");
    const r = card ? card.getBoundingClientRect() : null;
    return {
      balance_cents: e.model.balanceCents,
      next_line: document.querySelector(".econ-next")?.textContent || "",
      best_line: document.querySelector(".econ-best")?.textContent || "",
      progress: document.querySelector(".econ-more")?.textContent || "",
      card_visible: Boolean(card && !card.hidden && r && r.width > 0),
      card_rect: r ? { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) } : null,
      price_tags: document.querySelectorAll(".tool-btn .econ-price").length,
      locked_buttons: document.querySelectorAll('.tool-btn[data-locked="1"]').length,
      bowling_locked: document.querySelector('.tool-btn[data-tool-id="5"]')?.dataset.locked ?? null,
      stored: (() => {
        try {
          return JSON.parse(localStorage.getItem("squishy_economy_v1") || "null");
        } catch {
          return "bad";
        }
      })(),
      doc_width: document.documentElement.scrollWidth,
      view_width: window.innerWidth,
    };
  });
}

async function fling(page, dx, dy) {
  const b = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
  if (!b) return false;
  await page.mouse.move(b.cx, b.cy);
  await page.mouse.down();
  for (let k = 1; k <= 6; k++) {
    await page.mouse.move(b.cx + (dx * k) / 6, b.cy + (dy * k) / 6);
    await page.waitForTimeout(16);
  }
  await page.mouse.up();
  return true;
}

(async () => {
  if (!fs.existsSync(path.join(DIST_DIR, "index.html"))) throw new Error(`Built preview not found at ${DIST_DIR}`);
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const { server, url } = await startStaticServer(DIST_DIR);
  const rep = { url, console_errors: [], steps: {} };
  const browser = await chromium.launch({
    headless: true,
    channel: "chromium",
    args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"],
  });
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    page.on("console", (m) => {
      if (m.type() === "error") rep.console_errors.push(m.text().slice(0, 300));
    });
    page.on("pageerror", (e) => rep.console_errors.push("pageerror: " + String(e).slice(0, 300)));

    const t0 = Date.now();
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
    await waitReady(page);
    rep.ready_ms = Date.now() - t0;
    await page.evaluate(() => {
      window.__econRewards = [];
      window.__squishyEconomy.onReward((r) => window.__econRewards.push({ c: r.amountCents, f: Math.round(r.force), k: r.kind }));
    });
    await page.waitForTimeout(1500);
    rep.steps.start = await econState(page);

    // Three flings
    const flings = [
      [380, -160],
      [-380, -200],
      [0, -300],
    ];
    for (let i = 0; i < flings.length; i++) {
      await fling(page, flings[i][0], flings[i][1]);
      if (i === 0) {
        // Sample the pops for 2.5 s: a reward comes when the hit closes.
        const seen = new Set();
        let shot = false;
        for (let k = 0; k < 40; k++) {
          await page.waitForTimeout(60);
          const vis = await page.evaluate(() =>
            Array.from(document.querySelectorAll(".econ-pop"))
              .filter((p) => Number(getComputedStyle(p).opacity) > 0.3)
              .map((p) => {
                const r = p.getBoundingClientRect();
                return `${p.textContent} @${Math.round(r.x)},${Math.round(r.y)}`;
              }),
          );
          vis.forEach((v) => seen.add(v));
          if (vis.length && !shot) {
            shot = true;
            await page.screenshot({ path: path.join(OUT_DIR, "econ_fling.png") });
          }
        }
        rep.steps.pops_visible = Array.from(seen).slice(0, 12);
      } else {
        await page.waitForTimeout(2500);
      }
    }
    rep.steps.after_flings = await econState(page);
    rep.steps.rewards = await page.evaluate(() => window.__econRewards.slice(0, 40));

    // Import a save with money, then buy the bowling ball with two taps
    await page.evaluate(() =>
      window.__squishyEconomy.importText(JSON.stringify({ format: "squishy-economy", v: 1, money_cents: 10000, earned_cents: 10000 })),
    );
    await page.waitForTimeout(1200);
    rep.steps.after_import = await econState(page);
    await page.click('.tool-btn[data-tool-id="5"]');
    await page.waitForTimeout(300);
    rep.steps.after_first_tap = await econState(page);
    await page.click('.tool-btn[data-tool-id="5"]');
    await page.waitForTimeout(1500);
    rep.steps.after_buy = await econState(page);

    // The panel
    await page.click(".econ-more");
    await page.waitForTimeout(200);
    await page.screenshot({ path: path.join(OUT_DIR, "econ_panel_shop.png") });
    await page.click('.econ-tabs button:nth-child(3)');
    await page.waitForTimeout(200);
    rep.steps.challenges_rows = await page.evaluate(() => document.querySelectorAll(".econ-panel .econ-list li").length);
    await page.click(".econ-more");

    // Reload: the save comes back
    await page.reload({ waitUntil: "domcontentloaded" });
    await waitReady(page);
    await page.waitForTimeout(2500);
    rep.steps.after_reload = await econState(page);

    // Phone layout
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => window.dispatchEvent(new Event("resize")));
    await page.waitForTimeout(500);
    rep.steps.phone = await econState(page);
    await page.screenshot({ path: path.join(OUT_DIR, "econ_phone.png") });
  } catch (err) {
    rep.run_error = String(err && err.stack ? err.stack : err).slice(0, 600);
  } finally {
    await browser.close();
    server.close();
  }
  fs.writeFileSync(OUT_FILE, JSON.stringify(rep, null, 2));
  const s = rep.steps;
  console.log(
    JSON.stringify(
      {
        ready_ms: rep.ready_ms,
        errors: rep.console_errors.length,
        run_error: rep.run_error || null,
        start: s.start && { card: s.start.card_visible, next: s.start.next_line, tags: s.start.price_tags, locked: s.start.locked_buttons },
        pops_visible: s.pops_visible,
        flings_cents: s.after_flings && s.after_flings.balance_cents,
        rewards: s.rewards && s.rewards.length,
        import_cents: s.after_import && s.after_import.balance_cents,
        first_tap_locked: s.after_first_tap && s.after_first_tap.bowling_locked,
        bought_locked: s.after_buy && s.after_buy.bowling_locked,
        after_buy_cents: s.after_buy && s.after_buy.balance_cents,
        challenges_rows: s.challenges_rows,
        reload: s.after_reload && { cents: s.after_reload.balance_cents, bowling_locked: s.after_reload.bowling_locked },
        phone: s.phone && { rect: s.phone.card_rect, doc_width: s.phone.doc_width, view: s.phone.view_width },
      },
      null,
      2,
    ),
  );
})().catch((err) => {
  console.error(String(err && err.stack ? err.stack : err));
  process.exit(1);
});
