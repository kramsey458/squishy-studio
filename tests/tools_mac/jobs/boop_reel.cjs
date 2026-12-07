// A short video of scripted play on the web preview: a job for a helper computer (scripts/mac_job.py).
//
// It opens the page at --url in Playwright's Chromium with the real GPU, records the page as a video,
// and plays a fixed script with the mouse: lift and shake, throw at a wall, balls, a nail and a pull, pokes.
// It writes the video (webm), three screenshots and a small report with the console errors.
// This is NOT a gate of the build: it shows what the stand-in physics looks like on one computer.
//
//   node boop_reel.cjs --url https://<user>.github.io/<repo>/ --out out
"use strict";

const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const URL_ = arg("--url", "");
const OUT = arg("--out", "out");
const W = Number(arg("--width", "1280"));
const H = Number(arg("--height", "720"));

(async () => {
  if (!URL_) throw new Error("--url is required");
  fs.mkdirSync(OUT, { recursive: true });
  const rep = { url: URL_, console_errors: [], steps: [] };
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  const browser = await chromium.launch({ headless: true, channel: "chromium", args: metal });
  const ctx = await browser.newContext({
    viewport: { width: W, height: H },
    recordVideo: { dir: OUT, size: { width: W, height: H } },
  });
  const page = await ctx.newPage();
  page.on("console", (m) => { if (m.type() === "error") rep.console_errors.push(m.text().slice(0, 300)); });
  page.on("pageerror", (e) => rep.console_errors.push("pageerror: " + String(e).slice(0, 300)));
  await page.goto(URL_, { waitUntil: "domcontentloaded", timeout: 60000 });
  await page.waitForFunction(() => window.__squishy && window.__squishy.connectionState === "ready",
    null, { timeout: 240000 });
  await page.waitForTimeout(1500);

  const bounds = () => page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const tool = async (name) => {
    const ok = await page.evaluate((n) => {
      const b = [...document.querySelectorAll(".tool-btn")].find(
        (e) => (e.dataset.toolName || "").toLowerCase() === n || (e.textContent || "").trim().toLowerCase().startsWith(n));
      if (!b || b.dataset.locked === "1") return false;
      b.click();
      return true;
    }, name);
    rep.steps.push({ tool: name, ok });
    await page.waitForTimeout(250);
    return ok;
  };
  const at = async () => {
    const b = await bounds();
    return b ? { x: clamp(b.cx, 60, W - 60), y: clamp(b.cy, 90, H - 200) } : { x: W / 2, y: H / 2 };
  };
  const drag = async (path_, stepMs) => {
    const p0 = await at();
    await page.mouse.move(p0.x, p0.y);
    await page.mouse.down();
    for (const [dx, dy, steps] of path_) {
      await page.mouse.move(clamp(p0.x + dx, 20, W - 20), clamp(p0.y + dy, 80, H - 190), { steps });
      await page.waitForTimeout(stepMs);
    }
    await page.mouse.up();
  };

  // 1. Lift and shake, then let go.
  await tool("grab");
  await drag([[0, -170, 10], [140, -170, 3], [-140, -170, 3], [140, -170, 3], [-140, -170, 3], [0, -170, 3]], 60);
  await page.waitForTimeout(1600);
  await page.screenshot({ path: path.join(OUT, "reel_1_shake.png") });

  // 2. A hard throw at the right wall.
  await drag([[0, -120, 8], [-200, -120, 6], [420, -200, 3]], 30);
  await page.waitForTimeout(700);
  await page.screenshot({ path: path.join(OUT, "reel_2_wall.png") });
  await page.waitForTimeout(4200); // long enough to see Boop lie limp and get up

  // 3. Fast pokes.
  if (await tool("poke")) {
    for (let i = 0; i < 4; i++) {
      const p = await at();
      await page.mouse.move(p.x - 260, p.y - 40);
      await page.mouse.down();
      await page.mouse.move(p.x + 40, p.y, { steps: 2 });
      await page.mouse.up();
      await page.waitForTimeout(700);
    }
  }

  // 4. Balls at Boop (a tap throws at the point).
  if (await tool("ball")) {
    for (let i = 0; i < 4; i++) {
      const p = await at();
      await page.mouse.click(p.x, p.y - 20);
      await page.waitForTimeout(800);
    }
  }
  await page.waitForTimeout(800);

  // 5. A nail, then a pull until it rips out.
  if (await tool("nail")) {
    const p = await at();
    await page.mouse.click(p.x, p.y - 30);
    await page.waitForTimeout(600);
    await tool("grab");
    await drag([[60, 40, 6], [200, 60, 8], [330, 80, 8], [420, 20, 6]], 220);
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(OUT, "reel_3_nail.png") });
  }
  await page.waitForTimeout(2500);

  rep.money_text = await page.evaluate(() => {
    const e = document.querySelector(".econ-money");
    return e ? e.textContent : null;
  });
  rep.app_errors = await page.evaluate(() => window.__squishy.consoleErrors || []);
  const video = page.video();
  await ctx.close();
  await browser.close();
  if (video) {
    const src = await video.path();
    const dst = path.join(OUT, "boop_reel.webm");
    fs.renameSync(src, dst);
    rep.video = dst;
    rep.video_bytes = fs.statSync(dst).size;
  }
  fs.writeFileSync(path.join(OUT, "boop_reel.json"), JSON.stringify(rep, null, 2));
  console.log(JSON.stringify(rep, null, 2));
})().catch((e) => { console.error(e); process.exit(1); });
