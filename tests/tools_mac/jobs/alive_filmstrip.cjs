// Capture 6-panel WebGL filmstrips of each Boop body reflex (CPU stand-in):
//   1. Pointer fear / cower (fast looming hover cursor -> lean away, head duck, arms guard)
//   2. Pre-impact brace -> hard crate strike -> violent limp stun collapse (0 J active work)
//   3. Floor scramble (lying flat, pointer far -> arm push-off & righting upright)
//   4. Floor fetal curl & face cover (lying flat, pointer close -> compact curled ball)
//
// Usage on helper Mac (scripts/mac_job.py):
//   node tests/tools_mac/jobs/alive_filmstrip.cjs --out-dir out --python /path/to/python
"use strict";

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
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
        ctx.fillStyle = "rgba(15, 23, 42, 0.80)";
        ctx.fillRect(x + 8, y + 8, Math.min(tw - 16, 360), 26);
        ctx.fillStyle = "#f8fafc";
        ctx.font = "bold 13px monospace";
        ctx.fillText(labs[idx] || "", x + 14, y + 25);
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
    await page.goto(`http://127.0.0.1:${srv.port}/?ui=0&cam=front`, {
      waitUntil: "domcontentloaded",
      timeout: 30000,
    });
    await page.waitForFunction(
      () => window.__squishy && window.__squishy.connectionState === "ready",
      null,
      { timeout: 30000 }
    );

    // -----------------------------------------------------------------
    // 1) Pointer Fear / Cower (fast hover lunge toward Boop's head)
    // -----------------------------------------------------------------
    await page.evaluate(async () => {
      await Promise.all([
        window.__squishy.sendCommand({ cmd: "reset" }),
        window.__squishy.sendCommand({ cmd: "set_preset", preset: 1 }),
        window.__squishy.sendCommand({ cmd: "set_reflexes", on: true }),
        window.__squishy.sendCommand({ cmd: "test_step", frames: 20 }),
      ]);
    });
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));

    const bCower = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    const headX = bCower?.parts?.head?.x ?? 320;
    const headY = bCower?.parts?.head?.y ?? 180;
    const cowerTiles = [];
    const cowerLabels = [];
    cowerTiles.push((await page.screenshot({ type: "png" })).toString("base64"));
    cowerLabels.push("cower 0ms: calm stand");

    // Fast hover lunge from right side toward Boop's head
    const startX = Math.min(620, headX + 220);
    await page.mouse.move(startX, headY);
    await stepAndWait(page, 1);
    const captureSteps = new Set([3, 6, 9, 12, 15]);
    for (let k = 1; k <= 15; k++) {
      const mx = startX - k * 14;
      await page.mouse.move(Math.max(20, mx), headY);
      await stepAndWait(page, 1);
      if (captureSteps.has(k)) {
        cowerTiles.push((await page.screenshot({ type: "png" })).toString("base64"));
        cowerLabels.push(`cower ${Math.round(k * 16.67)}ms: duck in place`);
      }
    }
    await stitchStrip(page, cowerTiles, cowerLabels, path.join(OUT_DIR, "filmstrip_reflex_cower.png"));

    // -----------------------------------------------------------------
    // 2) Pre-impact Brace -> Crate Strike -> Violent Limp Collapse
    // -----------------------------------------------------------------
    await page.evaluate(async () => {
      await Promise.all([
        window.__squishy.sendCommand({ cmd: "reset" }),
        window.__squishy.sendCommand({ cmd: "set_preset", preset: 1 }),
        window.__squishy.sendCommand({ cmd: "set_reflexes", on: true }),
        window.__squishy.sendCommand({ cmd: "test_step", frames: 15 }),
      ]);
      await Promise.all([
        window.__squishy.sendCommand({
          cmd: "test_spawn",
          kind: 1,
          pos: [-0.85, 0.24, 0.0],
          vel: [5.0, 0.35, 0.0],
        }),
        window.__squishy.sendCommand({ cmd: "test_step", frames: 1 }),
      ]);
    });
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));

    const braceSteps = [
      [0, "brace 17ms: crate incoming"],
      [4, "brace 83ms: stiffen & tuck"],
      [3, "brace 133ms: braced impact"],
      [7, "limp 250ms: stunned (0 W)"],
      [21, "limp 600ms: ragdoll on floor"],
      [30, "limp 1100ms: extended limp"],
    ];
    const braceTiles = [];
    const braceLabels = [];
    for (const [df, lab] of braceSteps) {
      if (df > 0) await stepAndWait(page, df);
      braceTiles.push((await page.screenshot({ type: "png" })).toString("base64"));
      braceLabels.push(lab);
    }
    await stitchStrip(page, braceTiles, braceLabels, path.join(OUT_DIR, "filmstrip_reflex_brace_limp.png"));

    // -----------------------------------------------------------------
    // 3) Floor Scramble (lying flat, pointer far -> pushes upright)
    // -----------------------------------------------------------------
    await page.goto(`http://127.0.0.1:${srv.port}/?ui=0&cam=three_quarter`, {
      waitUntil: "domcontentloaded",
      timeout: 30000,
    });
    await page.waitForFunction(
      () => window.__squishy && window.__squishy.connectionState === "ready",
      null,
      { timeout: 30000 }
    );
    const s45 = Math.sin(Math.PI / 4);
    await page.evaluate(async (q) => {
      await Promise.all([
        window.__squishy.sendCommand({ cmd: "reset" }),
        window.__squishy.sendCommand({ cmd: "set_preset", preset: 1 }),
        window.__squishy.sendCommand({ cmd: "set_reflexes", on: true }),
        window.__squishy.sendCommand({
          cmd: "test_place",
          body: 0,
          pos: [0.0, 0.14, 0.0],
          orient: [q, 0.0, 0.0, q],
          vel: [0.0, 0.0, 0.0],
          rest: true,
        }),
        window.__squishy.sendCommand({ cmd: "test_step", frames: 1 }),
      ]);
    }, s45);
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));

    const scrSteps = [
      [0, "scramble 0.00s: lying flat"],
      [24, "scramble 0.40s: arms push mat"],
      [27, "scramble 0.85s: torso lifting"],
      [24, "scramble 1.25s: >60% height"],
      [30, "scramble 1.75s: legs under"],
      [39, "scramble 2.40s: standing up"],
    ];
    const scrTiles = [];
    const scrLabels = [];
    for (const [df, lab] of scrSteps) {
      if (df > 0) await stepAndWait(page, df);
      scrTiles.push((await page.screenshot({ type: "png" })).toString("base64"));
      scrLabels.push(lab);
    }
    await stitchStrip(page, scrTiles, scrLabels, path.join(OUT_DIR, "filmstrip_reflex_scramble.png"));

    // -----------------------------------------------------------------
    // 4) Floor Fetal Curl & Face Cover (lying flat, pointer close < 0.3 m)
    // -----------------------------------------------------------------
    await page.evaluate(async (q) => {
      await Promise.all([
        window.__squishy.sendCommand({ cmd: "reset" }),
        window.__squishy.sendCommand({ cmd: "set_preset", preset: 1 }),
        window.__squishy.sendCommand({ cmd: "set_reflexes", on: true }),
        window.__squishy.sendCommand({
          cmd: "test_place",
          body: 0,
          pos: [0.0, 0.12, 0.0],
          orient: [q, 0.0, 0.0, q],
          vel: [0.0, 0.0, 0.0],
          rest: true,
        }),
        window.__squishy.sendCommand({ cmd: "test_step", frames: 1 }),
      ]);
    }, s45);
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));

    const bCurl = await page.evaluate(() => window.__squishy.getBodyScreenBounds(0));
    const cx = bCurl ? bCurl.cx : 320;
    const cy = bCurl ? bCurl.cy - 20 : 210;
    // Hover pointer right over lying Boop (within 0.3 m)
    await page.mouse.move(cx, cy);
    const curlSteps = [
      [0, "curl 0ms: lying flat"],
      [6, "curl 100ms: tucking knees"],
      [8, "curl 233ms: covering face"],
      [12, "curl 433ms: fetal ball"],
      [16, "curl 700ms: curled tight"],
      [18, "curl 1000ms: hiding still"],
    ];
    const curlTiles = [];
    const curlLabels = [];
    for (const [df, lab] of curlSteps) {
      if (df > 0) await stepAndWait(page, df);
      curlTiles.push((await page.screenshot({ type: "png" })).toString("base64"));
      curlLabels.push(lab);
    }
    await stitchStrip(page, curlTiles, curlLabels, path.join(OUT_DIR, "filmstrip_reflex_curl.png"));

    fs.writeFileSync(
      path.join(OUT_DIR, "alive_filmstrip.json"),
      JSON.stringify({ errors, strips: 4 }, null, 2)
    );
    console.log(JSON.stringify({ errors: errors.length, strips: 4 }));
  } finally {
    await browser.close();
    srv.proc.kill();
  }
})().catch((e) => {
  console.error(String((e && e.stack) || e));
  process.exit(1);
});
