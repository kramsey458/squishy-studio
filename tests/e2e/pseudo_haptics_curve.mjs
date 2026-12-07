/**
 * Tabulate and plot hand position vs. virtual cursor position for a slow
 * grab-pull to tear failure using PseudoHapticsController (C1).
 *
 * Writes:
 *   tests/e2e/out/pseudo_haptics_curve.txt  (human-readable table + ASCII plot)
 *   tests/e2e/out/pseudo_haptics_curve.csv  (full 60 Hz trace)
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { PseudoHapticsController } from "../../client/src/pseudo_haptics.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = path.join(__dirname, "out");

/**
 * Simulate a slow constant-velocity pull (240 px/s) to tear failure at t = 1.20 s,
 * followed by 0.40 s post-tear snap-release recoil and settle.
 *
 * @param {{ preset?: number, frost?: number, glue?: number, intensity?: number, hz?: number }} [opts]
 */
export function simulatePullToFailure(opts = {}) {
  const preset = opts.preset ?? 1; // Gummy
  const frost = opts.frost ?? 0.0;
  const glue = opts.glue ?? 0.0;
  const intensity = opts.intensity ?? 1.0;
  const hz = opts.hz ?? 60;
  const dt = 1.0 / hz;

  const totalSec = 1.6;
  const tearSec = 1.2;
  const handSpeedPx = 240.0; // steady pull (~63 mm/s on 96 DPI)
  const pxPerMetre = 1200.0; // approx screen projection at default camera distance

  const ctrl = new PseudoHapticsController({ enabled: true, intensity });

  let handX = 0;
  let cursorX = 0;
  let cursorY = 0;
  let torn = false;
  let minGainBeforeTear = Infinity;
  let minGainTearProg = 0;
  let peakSnapGain = 1.0;
  let snapOvershootPx = 0;

  const rows = [];
  const totalSteps = Math.round(totalSec * hz);

  for (let i = 0; i <= totalSteps; i++) {
    const t = i * dt;
    const rawDx = handSpeedPx * dt;
    const rawDy = 0;

    if (!torn && t >= tearSec) {
      torn = true;
      ctrl.onTear({ pullDirX: 1, pullDirY: 0, preset, strength: 1.0 });
    }

    // Grab spring extension grows smoothly with virtual pull until tear
    const grabActive = !torn;
    const tearProgress = grabActive ? Math.min(1.0, t / tearSec) : 0;
    const extension = grabActive ? Math.max(0, (cursorX / pxPerMetre) * 0.95) : 0;

    const res = ctrl.step({
      dx: rawDx,
      dy: rawDy,
      dt,
      grabActive,
      extension,
      pullDirX: 1,
      pullDirY: 0,
      tearProgress,
      frost,
      glue,
      preset,
    });

    handX += rawDx;
    cursorX += res.dx;
    cursorY += res.dy;

    if (grabActive && res.gain < minGainBeforeTear) {
      minGainBeforeTear = res.gain;
      minGainTearProg = tearProgress;
    }
    if (res.isSnapping) {
      if (res.gain > peakSnapGain) peakSnapGain = res.gain;
      snapOvershootPx += res.dx - rawDx;
    }

    rows.push({
      step: i,
      t,
      handX,
      cursorX,
      cursorY,
      lagPx: handX - cursorX,
      extension,
      tearProgress,
      gain: res.gain,
      detent: res.detentFactor,
      jitterY: res.jitterY,
      recoilX: res.recoilX,
      isSnapping: res.isSnapping,
    });
  }

  return {
    rows,
    summary: {
      preset,
      hz,
      totalSec,
      tearSec,
      finalHandX: handX,
      finalCursorX: cursorX,
      minGainBeforeTear,
      minGainTearProg,
      peakSnapGain,
      snapOvershootPx,
    },
  };
}

function buildAsciiPlot(rows, width = 64, height = 18) {
  const maxHand = rows[rows.length - 1].handX || 1;
  const maxCursor = Math.max(maxHand, ...rows.map((r) => r.cursorX));
  const grid = Array.from({ length: height }, () => Array(width).fill(" "));

  // Diagonal reference line (1:1 unwarped cursor)
  for (let x = 0; x < width; x++) {
    const val = (x / (width - 1)) * maxHand;
    const y = height - 1 - Math.round((val / maxCursor) * (height - 1));
    if (y >= 0 && y < height) grid[y][x] = ".";
  }

  // Plot warped cursor trajectory
  for (const r of rows) {
    const x = Math.min(width - 1, Math.max(0, Math.round((r.handX / maxHand) * (width - 1))));
    const y = height - 1 - Math.min(height - 1, Math.max(0, Math.round((r.cursorX / maxCursor) * (height - 1))));
    const ch = r.isSnapping ? "!" : r.detent < 0.72 ? "#" : "*";
    grid[y][x] = ch;
  }

  const lines = [];
  lines.push("Virtual Cursor X (px) vs. Hand X (px)  [ . = 1:1 linear, * = pull, # = detent, ! = tear-snap ]");
  for (let y = 0; y < height; y++) {
    const yVal = Math.round(((height - 1 - y) / (height - 1)) * maxCursor);
    const label = String(yVal).padStart(4, " ");
    lines.push(`${label} |${grid[y].join("")}`);
  }
  lines.push("     +" + "-".repeat(width));
  lines.push(
    `     0${" ".repeat(Math.floor(width / 2) - 4)}${Math.round(maxHand / 2)} px${" ".repeat(
      Math.ceil(width / 2) - 6
    )}${Math.round(maxHand)} px`
  );
  return lines.join("\n");
}

export function writePullCurveArtifacts() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const { rows, summary } = simulatePullToFailure({ preset: 1, intensity: 1.0, hz: 60 });

  const csvLines = [
    "t_s,hand_px,cursor_px,cursor_y_px,lag_px,extension_m,tear_progress,gain,detent,jitter_y_px,recoil_x_px,snapping",
  ];
  for (const r of rows) {
    csvLines.push(
      [
        r.t.toFixed(4),
        r.handX.toFixed(2),
        r.cursorX.toFixed(2),
        r.cursorY.toFixed(3),
        r.lagPx.toFixed(2),
        r.extension.toFixed(4),
        r.tearProgress.toFixed(4),
        r.gain.toFixed(4),
        r.detent.toFixed(4),
        r.jitterY.toFixed(4),
        r.recoilX.toFixed(4),
        r.isSnapping ? 1 : 0,
      ].join(",")
    );
  }
  const csvPath = path.join(OUT_DIR, "pseudo_haptics_curve.csv");
  fs.writeFileSync(csvPath, csvLines.join("\n") + "\n", "utf8");

  const plot = buildAsciiPlot(rows);
  const tableLines = [
    "Pseudo-Haptics Slow Pull-to-Failure Curve (Gummy, 60 Hz, 240 px/s, tear at t = 1.20 s)",
    "======================================================================================",
    `Min gain before tear : ${summary.minGainBeforeTear.toFixed(4)}x at tear_progress = ${summary.minGainTearProg.toFixed(3)}`,
    `Peak tear-snap gain  : ${summary.peakSnapGain.toFixed(4)}x`,
    `Snap recoil overshoot: +${summary.snapOvershootPx.toFixed(2)} px over 90 ms`,
    "",
    plot,
    "",
    "  t(s) | hand(px) | cursor(px) | lag(px) | tear_p |  gain  | detent | jitterY | recoilX | phase",
    "-------+----------+------------+---------+--------+--------+--------+---------+---------+---------",
  ];

  // Sample every 0.05 s plus exact detent/tear/snap milestones
  const milestoneIndices = new Set();
  for (let i = 0; i < rows.length; i += 3) milestoneIndices.add(i);
  for (let i = 0; i < rows.length; i++) {
    if (rows[i].isSnapping || Math.abs(rows[i].tearProgress - 0.85) < 0.02) {
      milestoneIndices.add(i);
    }
  }
  const sortedIdx = Array.from(milestoneIndices).sort((a, b) => a - b);
  for (const idx of sortedIdx) {
    const r = rows[idx];
    const phase = r.isSnapping
      ? "SNAP"
      : r.detent < 0.72
      ? "DETENT"
      : r.tearProgress > 0
      ? "PULL"
      : "POST";
    tableLines.push(
      `${r.t.toFixed(2).padStart(6)} | ${r.handX.toFixed(1).padStart(8)} | ${r.cursorX
        .toFixed(1)
        .padStart(10)} | ${r.lagPx.toFixed(1).padStart(7)} | ${r.tearProgress
        .toFixed(2)
        .padStart(6)} | ${r.gain.toFixed(3).padStart(6)} | ${r.detent
        .toFixed(3)
        .padStart(6)} | ${r.jitterY.toFixed(2).padStart(7)} | ${r.recoilX
        .toFixed(2)
        .padStart(7)} | ${phase}`
    );
  }

  const txtPath = path.join(OUT_DIR, "pseudo_haptics_curve.txt");
  fs.writeFileSync(txtPath, tableLines.join("\n") + "\n", "utf8");
  return { txtPath, csvPath, summary };
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  const { txtPath, csvPath, summary } = writePullCurveArtifacts();
  console.log("Wrote:", path.relative(process.cwd(), txtPath));
  console.log("Wrote:", path.relative(process.cwd(), csvPath));
  console.log("Summary:", JSON.stringify(summary));
}
