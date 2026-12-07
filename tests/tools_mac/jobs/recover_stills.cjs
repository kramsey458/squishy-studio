// Gate S9: capture one still picture at rest after a full-charged bowling ball
// for each of the 4 materials (Rubber, Jelly, Gummy, Dough) from the default camera.
//
// Usage (via scripts/mac_job.py):
//   node tests/tools_mac/jobs/recover_stills.cjs --out-dir out/recover_shots
"use strict";

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const OUT_DIR = arg("--out-dir", "out/recover_shots");
const PY = arg("--python", "python");

const MATERIALS = [
  { preset: 2, name: "rubber", settleFrames: 360 }, // 6.0 s
  { preset: 0, name: "jelly", settleFrames: 360 },  // 6.0 s
  { preset: 1, name: "gummy", settleFrames: 390 },  // 6.5 s
  { preset: 3, name: "dough", settleFrames: 600 },  // 10.0 s
];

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
      () => reject(new Error("server timeout: " + buf)),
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
    p.on("exit", (c) => reject(new Error("server exited " + c + ": " + buf)));
  });
}

async function stepFrames(page, n) {
  const chunk = 60;
  let rem = n;
  while (rem > 0) {
    const k = Math.min(chunk, rem);
    await page.evaluate(async (f) => {
      await window.__squishy.sendCommand({ cmd: "test_step", frames: f });
    }, k);
    rem -= k;
  }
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
  const browser = await chromium.launch({
    headless: true,
    channel: "chromium",
    args: metal,
  });
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  const errors = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text().slice(0, 200));
  });
  page.on("pageerror", (e) => errors.push(String(e).slice(0, 200)));

  try {
    console.log(`Server ready on port ${srv.port}`);
    // Default camera (fitted still view, no ?cam override)
    await page.goto(`http://127.0.0.1:${srv.port}/?ui=0`, {
      waitUntil: "domcontentloaded",
      timeout: 30000,
    });
    await page.waitForFunction(
      () => window.__squishy && window.__squishy.connectionState === "ready",
      null,
      { timeout: 30000 }
    );
    console.log("Client ready");

    const summary = [];
    for (const mat of MATERIALS) {
      await page.evaluate(async (preset) => {
        await Promise.all([
          window.__squishy.sendCommand({ cmd: "reset" }),
          window.__squishy.sendCommand({ cmd: "set_sandbox", on: true }),
          window.__squishy.sendCommand({ cmd: "set_preset", preset }),
          window.__squishy.sendCommand({ cmd: "set_reflexes", on: true }),
          window.__squishy.sendCommand({ cmd: "test_step", frames: 20 }),
        ]);
      }, mat.preset);
      await page.evaluate(
        () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))
      );

      // Select bowling ball tool (id 5) and fire a REAL full-charge bowling ball (32 m/s)
      // aimed at Boop's torso via real pointer press -> 66-tick still hold -> release!
      await page.evaluate(() => {
        window.__squishy.selectTool(5);
      });
      await stepFrames(page, 2);

      const pt = await page.evaluate(() => {
        const b = window.__squishy.getBodyScreenBounds(0);
        return { x: (b.minX + b.maxX) * 0.5, y: b.minY + (b.maxY - b.minY) * 0.45 };
      });
      console.log(`[${mat.name}] aiming at (${pt.x.toFixed(1)}, ${pt.y.toFixed(1)})`);

      await page.mouse.move(pt.x, pt.y);
      await page.waitForTimeout(40);
      await page.mouse.down({ button: "left" });
      await page.waitForTimeout(40);
      await stepFrames(page, 66); // > 1.05 s full charge
      await page.mouse.up({ button: "left" });
      await page.waitForTimeout(40);
      await stepFrames(page, 2);
      // Move hover pointer away from Boop so Boop recovers naturally
      await page.mouse.move(24, 24);
      await page.waitForTimeout(40);

      // Step through full hit + recovery to rest
      await stepFrames(page, mat.settleFrames);

      const shotPath = path.join(OUT_DIR, `${mat.name}_rest.png`);
      await page.screenshot({ path: shotPath, type: "png" });
      const info = await page.evaluate(() => ({
        metrics: window.__squishy.getMetrics(),
        bounds: window.__squishy.getBodyScreenBounds(0),
      }));
      summary.push({
        material: mat.name,
        preset: mat.preset,
        frames: mat.settleFrames,
        path: shotPath,
        aim: pt,
        propsCount: info.metrics.propsCount,
        body: info.metrics.bodies?.[0] || null,
        bounds: info.bounds,
      });
      console.log(
        `Captured ${shotPath} props=${info.metrics.propsCount} state=${info.metrics.bodies?.[0]?.state}`
      );
    }

    fs.writeFileSync(
      path.join(OUT_DIR, "manifest.json"),
      JSON.stringify({ summary, errors }, null, 2)
    );
    if (errors.length) {
      console.error("Browser errors:", errors);
      process.exitCode = 1;
    }
  } finally {
    await browser.close();
    srv.proc.kill();
  }
})();
