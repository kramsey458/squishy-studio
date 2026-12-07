"use strict";
/**
 * Capture 12 closeup frames (Wall hit Feel ON vs Feel OFF, t-2..t+3) at true 60 Hz cadence
 * using Node Playwright. Blits each rAF to an offscreen 2D canvas (< 1 ms) so PNG encoding
 * never stalls the clock across the 20-42 ms hit-stop window.
 */

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const OUT_DIR = process.argv[2] || path.join("tests", "e2e", "out", "closeup");
const PY = process.argv[3] || "python";

function startMock() {
  return new Promise((resolve, reject) => {
    const p = spawn(
      PY,
      ["tests/e2e/mock_server.py", "--port", "0", "--test-commands", "--loading-ms", "200", "--no-pid-file"],
      { stdio: ["ignore", "pipe", "pipe"] }
    );
    let buf = "";
    const timer = setTimeout(() => reject(new Error("mock_server timeout: " + buf)), 20000);
    p.stdout.on("data", (d) => {
      buf += d.toString();
      const m = buf.match(/MOCK_SERVER_READY http:\/\/127\.0\.0\.1:(\d+)\//);
      if (m) {
        clearTimeout(timer);
        resolve({ proc: p, port: Number(m[1]) });
      }
    });
    p.stderr.on("data", (d) => {
      buf += d.toString();
    });
    p.on("exit", (c) => reject(new Error("mock_server exited " + c + ": " + buf)));
  });
}

async function launchBrowser() {
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  const sw = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"];
  const candidates = process.platform === "darwin"
    ? [
        { headless: true, args: metal },
        { headless: true, channel: "chromium", args: metal },
        { headless: true, args: sw },
      ]
    : [{ headless: true, args: sw }];
  let lastErr = null;
  for (const opts of candidates) {
    try {
      return await chromium.launch(opts);
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr;
}

(async () => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const mock = await startMock();
  const url = `http://127.0.0.1:${mock.port}/`;
  const browser = await launchBrowser();
  const consoleErrors = [];
  const pageErrors = [];
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 720 } });
    const page = await context.newPage();
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(String(err)));

    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 20000 });
    await page.waitForFunction(
      () =>
        window.__squishy &&
        window.__squishy.connectionState === "ready" &&
        window.__squishy.getMetrics().snapshotsReceived >= 5,
      null,
      { timeout: 25000 }
    );
    await page.waitForTimeout(300);

    const renderer = await page.evaluate(() => window.__squishy.renderer);
    await page.evaluate(() => {
      window.__squishy.setUiVisible(false);
      window.__squishy.setDebugVisible(false);
    });
    await page.evaluate(() => window.__squishy.sendCommand({ cmd: "test_pause", on: true }));

    const camPos = [0.46, 0.54, 1.02];
    const camTgt = [0.98, 0.52, 0.0];
    const frames = [];

    for (const [feelOn, tagId, rowLbl] of [
      [true, "on", "Wall hit ON"],
      [false, "off", "Wall hit OFF"],
    ]) {
      // Run the entire 6-frame burst inside the page with <1 ms offscreen canvas blits
      // so the real 60 Hz cadence across t=0 -> t+1 -> t+2 -> t+3 is preserved faithfully.
      const rowData = await page.evaluate(
        async ({ on, cPos, cTgt }) => {
          const waitRaf = (n = 1) =>
            new Promise((resolve) => {
              let k = 0;
              const f = () => {
                if (++k >= n) resolve();
                else requestAnimationFrame(f);
              };
              requestAnimationFrame(f);
            });
          const glCanvas = document.querySelector("canvas");
          const w = glCanvas.width;
          const h = glCanvas.height;

          window.__squishy.setFeelSettings({ intensity: on ? 1.0 : 0.0, cameraShake: on, reducedMotion: false });
          window.__squishy.setCamera(cPos, cTgt);
          await window.__squishy.sendCommand({ cmd: "test_feel_reel", moment: "wall_hit" });

          // Advance ticks 0..9 (10 steps) cleanly
          await window.__squishy.sendCommand({ cmd: "test_step", frames: 1 });
          await waitRaf(2);
          for (let k = 0; k < 4; k++) {
            await window.__squishy.sendCommand({ cmd: "test_step", frames: 2 });
            await waitRaf(1);
          }
          await window.__squishy.sendCommand({ cmd: "test_step", frames: 1 });
          await waitRaf(1);

          const rels = ["t-2", "t-1", "t=0 impact", "t+1", "t+2", "t+3"];
          const buffers = [];
          for (let i = 0; i < rels.length; i++) {
            const c = document.createElement("canvas");
            c.width = w;
            c.height = h;
            buffers.push(c);
          }

          const recs = [];
          for (let relIdx = 0; relIdx < rels.length; relIdx++) {
            await window.__squishy.sendCommand({ cmd: "test_step", frames: 1 });
            // Wait 1 rAF per simulation tick during the impact burst (true 60 Hz cadence!)
            await waitRaf(1);
            window.__squishy.render();
            const ctx = buffers[relIdx].getContext("2d");
            ctx.drawImage(glCanvas, 0, 0);
            recs.push({
              rel: rels[relIdx],
              alignment: window.__squishy.getFaceHeadAlignment(0),
              bounds: window.__squishy.getBodyScreenBounds(0),
              feelState: window.__squishy.getFeelState(),
              dpr: window.devicePixelRatio || 1,
            });
          }

          // Encode PNGs AFTER the timing-sensitive burst finishes
          for (let i = 0; i < recs.length; i++) {
            recs[i].pngDataUrl = buffers[i].toDataURL("image/png");
          }
          return recs;
        },
        { on: feelOn, cPos: camPos, cTgt: camTgt }
      );

      for (let relIdx = 0; relIdx < rowData.length; relIdx++) {
        const rec = rowData[relIdx];
        const al = rec.alignment;
        const holdTag = al && al.holdActive ? " [HOLD]" : "";
        const wStr = al ? ` w=${Number(al.drawnBodyWidth).toFixed(2)}m` : "";
        const fileName = `closeup_wall_${tagId}_${relIdx}.png`;
        const b64 = rec.pngDataUrl.replace(/^data:image\/png;base64,/, "");
        fs.writeFileSync(path.join(OUT_DIR, fileName), Buffer.from(b64, "base64"));
        frames.push({
          file: fileName,
          label: `${rowLbl} ${rec.rel}${holdTag}${wStr}`,
          feelOn,
          rel: rec.rel,
          alignment: al,
          bounds: rec.bounds,
          feelState: rec.feelState,
        });
      }
    }

    const hookErrors = await page.evaluate(() => window.__squishy.consoleErrors);
    const meta = {
      renderer,
      consoleErrors: [...consoleErrors, ...pageErrors, ...(hookErrors || []).map((e) => e.message)],
      frames,
    };
    fs.writeFileSync(path.join(OUT_DIR, "closeup_meta.json"), JSON.stringify(meta, null, 2) + "\n");
    console.log("CLOSEUP_DONE", JSON.stringify({ renderer, nFrames: frames.length, errors: meta.consoleErrors.length }));
  } finally {
    await browser.close();
    mock.proc.kill("SIGTERM");
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
