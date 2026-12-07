// Capture 6-panel filmstrips of a 10 m/s wall hit and an 8 m/s bowling ball hit
// against the real Python ToyBackend server on a helper Mac (scripts/mac_job.py).
//
// Usage:
//   node tests/tools_mac/jobs/visceral_filmstrip.cjs --tag before --out-dir out
"use strict";

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const TAG = arg("--tag", "before");
const OUT_DIR = arg("--out-dir", "out");
const PY = arg("--python", "python");

function startServer() {
  return new Promise((resolve, reject) => {
    const p = spawn(
      PY,
      [
        "-m",
        "server",
        "--backend",
        "toy",
        "--pace",
        "step",
        "--port",
        "0",
        "--test-commands",
        "--allow-no-origin",
        "--no-pid-file",
        "--no-cmdlog",
      ],
      { stdio: ["ignore", "pipe", "pipe"] }
    );
    let buf = "";
    const timer = setTimeout(
      () => reject(new Error("server: timeout waiting for listening port: " + buf)),
      25000
    );
    const check = (chunk) => {
      buf += chunk.toString();
      const m = buf.match(/http:\/\/127\.0\.0\.1:(\d+)\//);
      if (m) {
        clearTimeout(timer);
        resolve({ proc: p, port: Number(m[1]) });
      }
    };
    p.stdout.on("data", check);
    p.stderr.on("data", check);
    p.on("exit", (c) => reject(new Error("server exited early, code " + c + ": " + buf)));
  });
}

async function stitchStrip(page, tileB64List, labels, outPath) {
  const pngB64 = await page.evaluate(
    async ({ tiles, labs }) => {
      const imgs = await Promise.all(
        tiles.map(
          (b64) =>
            new Promise((res, rej) => {
              const im = new Image();
              im.onload = () => res(im);
              im.onerror = rej;
              im.src = "data:image/png;base64," + b64;
            })
        )
      );
      const tw = imgs[0].width;
      const th = imgs[0].height;
      const cols = 3;
      const rows = Math.ceil(imgs.length / cols);
      const c = document.createElement("canvas");
      c.width = tw * cols;
      c.height = th * rows;
      const ctx = c.getContext("2d");
      ctx.fillStyle = "#0f172a";
      ctx.fillRect(0, 0, c.width, c.height);
      imgs.forEach((im, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const x = col * tw;
        const y = row * th;
        ctx.drawImage(im, x, y);
        ctx.strokeStyle = "rgba(255,255,255,0.22)";
        ctx.lineWidth = 2;
        ctx.strokeRect(x + 1, y + 1, tw - 2, th - 2);
        ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
        ctx.fillRect(x + 8, y + 8, Math.min(tw - 16, 290), 26);
        ctx.fillStyle = "#f8fafc";
        ctx.font = "bold 14px monospace";
        ctx.fillText(labs[idx] || "", x + 16, y + 26);
      });
      return c.toDataURL("image/png").split(",")[1];
    },
    { tiles: tileB64List, labs: labels }
  );
  fs.writeFileSync(outPath, Buffer.from(pngB64, "base64"));
}

async function stepAndWait(page, frames) {
  await page.evaluate(async (n) => {
    await window.__squishy.sendCommand({ cmd: "test_step", frames: n });
  }, frames);
  // Let Three.js render two rAFs after snapshot arrives
  await page.evaluate(
    () =>
      new Promise((r) =>
        requestAnimationFrame(() => requestAnimationFrame(() => r()))
      )
  );
}

(async () => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const srv = await startServer();
  const metal = [
    "--use-angle=metal",
    "--enable-gpu",
    "--ignore-gpu-blocklist",
    "--enable-gpu-rasterization",
  ];
  const browser = await chromium.launch({ headless: true, channel: "chromium", args: metal });
  const page = await browser.newPage({ viewport: { width: 640, height: 400 } });
  const errors = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text().slice(0, 200));
  });
  page.on("pageerror", (e) => errors.push(String(e).slice(0, 200)));

  try {
    // 1) 10 m/s wall hit into the back wall (z = -0.8) viewed from three_quarter so pancake + bulge are center-frame!
    await page.goto(`http://127.0.0.1:${srv.port}/?ui=0&cam=three_quarter`, {
      waitUntil: "domcontentloaded",
      timeout: 30000,
    });
    await page.waitForFunction(
      () => window.__squishy && window.__squishy.connectionState === "ready",
      null,
      { timeout: 30000 }
    );

    // 10 m/s wall hit (Jelly preset = 0) into back wall z = -0.8
    await page.evaluate(async () => {
      const p1 = window.__squishy.sendCommand({ cmd: "reset" });
      const p2 = window.__squishy.sendCommand({ cmd: "set_preset", preset: 0 });
      const p3 = window.__squishy.sendCommand({
        cmd: "test_place",
        body: 0,
        pos: [0.0, 0.22, -0.20],
        vel: [0.0, 0.25, -10.0],
        rest: true,
      });
      const p4 = window.__squishy.sendCommand({ cmd: "test_step", frames: 1 });
      await Promise.all([p1, p2, p3, p4]);
    });
    await page.evaluate(
      () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))
    );
    const wallFrames = [0, 2, 2, 2, 4, 8]; // cumulative: 1, 3, 5, 7, 11, 19
    const wallTiles = [];
    const wallLabels = [];
    let cum = 1;
    for (const df of wallFrames) {
      if (df > 0) {
        await stepAndWait(page, df);
        cum += df;
      }
      const buf = await page.screenshot({ type: "png" });
      wallTiles.push(buf.toString("base64"));
      wallLabels.push(`${TAG} wall 10m/s f=${cum} (${Math.round(cum * 16.67)}ms)`);
    }
    await stitchStrip(
      page,
      wallTiles,
      wallLabels,
      path.join(OUT_DIR, `filmstrip_wall10_${TAG}.png`)
    );

    // 2) 8 m/s bowling ball hit (Gummy preset = 1) viewed from front
    await page.goto(`http://127.0.0.1:${srv.port}/?ui=0&cam=front`, {
      waitUntil: "domcontentloaded",
      timeout: 30000,
    });
    await page.waitForFunction(
      () => window.__squishy && window.__squishy.connectionState === "ready",
      null,
      { timeout: 30000 }
    );
    await page.evaluate(async () => {
      const p1 = window.__squishy.sendCommand({ cmd: "reset" });
      const p2 = window.__squishy.sendCommand({ cmd: "set_preset", preset: 1 });
      const p3 = window.__squishy.sendCommand({
        cmd: "test_spawn",
        kind: 2,
        pos: [-0.46, 0.24, 0.0],
        vel: [8.0, 0.2, 0.0],
      });
      const p4 = window.__squishy.sendCommand({ cmd: "test_step", frames: 1 });
      await Promise.all([p1, p2, p3, p4]);
    });
    await page.evaluate(
      () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))
    );
    const bowlFrames = [0, 3, 2, 3, 5, 10]; // cumulative: 1, 4, 6, 9, 14, 24
    const bowlTiles = [];
    const bowlLabels = [];
    cum = 1;
    for (const df of bowlFrames) {
      if (df > 0) {
        await stepAndWait(page, df);
        cum += df;
      }
      const buf = await page.screenshot({ type: "png" });
      bowlTiles.push(buf.toString("base64"));
      bowlLabels.push(`${TAG} bowling 8m/s f=${cum} (${Math.round(cum * 16.67)}ms)`);
    }
    await stitchStrip(
      page,
      bowlTiles,
      bowlLabels,
      path.join(OUT_DIR, `filmstrip_bowling8_${TAG}.png`)
    );

    // 3) Physical Nail pinned + stretched taut + rip-out pop (when tag === "after")
    if (TAG === "after") {
      await page.evaluate(async () => {
        const p1 = window.__squishy.sendCommand({ cmd: "reset" });
        const p2 = window.__squishy.sendCommand({ cmd: "set_preset", preset: 1 });
        const p3 = window.__squishy.sendCommand({
          cmd: "test_place",
          body: 0,
          pos: [0.0, 0.36, 0.0],
          vel: [0.0, 0.0, 0.0],
          rest: true,
        });
        const p4 = window.__squishy.sendCommand({ cmd: "test_step", frames: 1 });
        await Promise.all([p1, p2, p3, p4]);
      });
      await page.evaluate(
        () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))
      );
      const bNail = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
      const nailTiles = [];
      const nailLabels = [];
      if (bNail && bNail.parts && bNail.parts.arm_l && bNail.parts.leg_r) {
        // Select Nail tool (key E / id 2) and click Boop's left hand to nail it in mid-air
        await page.keyboard.press("e");
        const hx = bNail.parts.arm_l.x;
        const hy = bNail.parts.arm_l.y;
        await page.mouse.move(hx, hy);
        await page.mouse.down();
        await stepAndWait(page, 2);
        await page.mouse.up();
        await stepAndWait(page, 18); // hang from nail!
        nailTiles.push((await page.screenshot({ type: "png" })).toString("base64"));
        nailLabels.push("after nail: hanging from hand");

        // Switch to Grab (key Q / id 0), grab opposite leg and yank hard to stretch taut & rip out!
        await page.keyboard.press("q");
        const bHang = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
        const fx = (bHang && bHang.parts && bHang.parts.leg_r ? bHang.parts.leg_r.x : bNail.cx - 40);
        const fy = (bHang && bHang.parts && bHang.parts.leg_r ? bHang.parts.leg_r.y : bNail.cy + 50);
        await page.mouse.move(fx, fy);
        await page.mouse.down();
        await stepAndWait(page, 2);
        const pulls = [
          [fx - 70, fy + 25, 4, "yanking taut (amber)"],
          [fx - 135, fy + 45, 5, "max tension (crimson!)"],
          [fx - 200, fy + 65, 5, "nail load peak"],
          [fx - 260, fy + 80, 6, "RIP-OUT POP + recoil!"],
          [fx - 260, fy + 80, 8, "snapped free!"],
        ];
        for (const [px, py, df, lab] of pulls) {
          await page.mouse.move(Math.max(12, px), Math.min(388, py));
          await stepAndWait(page, df);
          nailTiles.push((await page.screenshot({ type: "png" })).toString("base64"));
          nailLabels.push(lab);
        }
        await page.mouse.up();
        await stitchStrip(
          page,
          nailTiles,
          nailLabels,
          path.join(OUT_DIR, `filmstrip_nail_${TAG}.png`)
        );
      }
    }

    fs.writeFileSync(
      path.join(OUT_DIR, `filmstrip_${TAG}.json`),
      JSON.stringify({ tag: TAG, errors }, null, 2)
    );
    console.log(JSON.stringify({ tag: TAG, errors: errors.length }));
  } finally {
    await browser.close();
    srv.proc.kill();
  }
})().catch((e) => {
  console.error(String((e && e.stack) || e));
  process.exit(1);
});
