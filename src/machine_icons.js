/**
 * The marks of his machine's pieces (the tray and the Shop's Machine shelves), drawn in code.
 * The same shapes and colours as the 3D pieces (client/src/machine_view.js).
 */

import { ZONE_ICONS } from "./zone_icons.js";

const INK = "#2b211c";
const OR = "#f47a1c";
const ST = "#5f6b7a";
const IR = "#343c47";
const WD = "#a8743f";
const BL = "#2f7fd6";
const GD = "#f6b93b";
const RD = "#e2433a";
const PK = "#ff7fb0";
const TL = "#19b8a6";
const PU = "#8b5cf6";
const AIR = "#9fdcff";
// The breakables (the block world's colours, client/src/wreck_view.js)
const GL = "#9cd6ec";
const BR = "#b55841";
const CR = "#d9b27a";
const BA = "#d9483b";

/** A grid of blocks: cols x rows of w x h from (x, y) at the top left, each one a block. */
const blocks = (x, y, cols, rows, w, h, c, extra = "") => {
  let o = "";
  for (let r = 0; r < rows; r++) for (let k = 0; k < cols; k++) o += `<rect x="${x + k * w}" y="${y + r * h}" width="${w}" height="${h}" fill="${c}" stroke="${INK}" stroke-width="1.6"${extra}/>`;
  return o;
};

const svg = (body, vb = "0 0 64 46") => `<svg viewBox="${vb}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${body}</svg>`;
const ln = (d, c = INK, w = 2.5) => `<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
const sh = (d, c) => `<path d="${d}" fill="${c}" stroke="${INK}" stroke-width="2" stroke-linejoin="round"/>`;
const ci = (x, y, r, c) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" stroke="${INK}" stroke-width="2"/>`;
const post = (x, y) => ln(`M${x} ${y}V43`, IR, 3) + ln(`M${x - 6} 43h12`, IR, 3);

export const MACHINE_ICONS = Object.freeze({
  deck: svg(sh("M4 16h56v6H4z", WD) + ln("M10 22v21M54 22v21", IR, 3.5) + ln("M6 43h8M50 43h8", IR, 3) + sh("M24 12h16v4H24z", OR) + ln("M18 34h28M46 34l-4-3M46 34l-4 3", INK, 2)),
  kicker: svg(sh("M8 40h48v4H8z", "#7d5230") + ln("M16 40l4-10M44 40l-4-10", WD, 4) + sh("M10 34l42-14 3 6-42 14z", OR) + ln("M40 14l12-8M52 6l-1 7M52 6l-7 0", INK, 2.5)),
  spring: svg(sh("M14 40h36v4H14z", IR) + ln("M22 40c-6-3 6-5 0-8s6-5 0-8 6-5 0-8M42 40c-6-3 6-5 0-8s6-5 0-8 6-5 0-8", ST, 3) + sh("M14 12h36v5H14z", OR) + ln("M32 9V2M32 2l-4 4M32 2l4 4")),
  ramp: svg(sh("M4 43h56V20C40 34 20 43 4 43z", WD) + ln("M54 16l6-9M60 7l-1 7M60 7l-6 2")),
  fan: svg(`<rect x="16" y="2" width="32" height="34" rx="6" fill="${AIR}" opacity=".45"/>` + sh("M12 38h40v6H12z", BL) + ln("M24 30v-8M24 22l-3 4M24 22l3 4M40 30v-8M40 22l-3 4M40 22l3 4M32 20v-12M32 8l-3 4M32 8l3 4", "#ffffff", 2.5)),
  tramp: svg(ln("M14 38l-4 6M50 38l4 6M24 38v6M40 38v6", ST, 3) + `<ellipse cx="32" cy="36" rx="24" ry="5" fill="#23272e" stroke="${BL}" stroke-width="3"/>` + ln("M32 26V10M32 10l-4 4M32 10l4 4")),
  balloons: svg(post(32, 30) + ln("M32 30l-8-10M32 30l8-11M32 30V16", INK, 1.2) + ci(22, 14, 7, "#ffc233") + ci(41, 13, 7, "#ff6b5c") + ci(32, 9, 7, "#6bd2ff")),
  rocket: svg(post(30, 28) + `<circle cx="30" cy="22" r="13" fill="none" stroke="${GD}" stroke-width="3.5"/>` + sh("M18 25l22-10 6 1-3 5-22 10z", RD) + `<path d="M17 27l-8 5 4-8z" fill="#ffb03a"/>`),
  cannon: svg(post(30, 26) + sh("M14 30l30-18 6 9-30 18z", PU) + sh("M8 36l8-14 7 12-9 6z", ST) + ci(30, 26, 4, IR)),
  rollers: svg(ln("M14 4v40M50 4v40", ST, 3.5) + ln("M12 4h40", OR, 4) + ci(32, 33, 9, "#23272e") + ci(32, 13, 9, "#23272e") + ln("M2 23h12M52 23h10M58 23l-4-3M58 23l-4 3", INK, 2.5)),
  stretcher: svg(post(36, 24) + ln("M36 24l-12-12M36 24l-12 12", TL, 4) + ln("M24 12q-14 12 0 24", PK, 3.5) + ln("M40 22l14-10M54 12l-6 0M54 12l-1 6")),
  whirler: svg(post(24, 28) + ln("M24 28l24-18", OR, 4) + `<circle cx="50" cy="9" r="6" fill="none" stroke="${BL}" stroke-width="3"/>` + ci(24, 28, 4.5, GD) + `<path d="M10 20a16 16 0 0 1 6-12" fill="none" stroke="${INK}" stroke-width="2" stroke-dasharray="3 3"/>`),
  pump: svg(sh("M8 40h48v4H8z", IR) + sh("M12 18h14v22H12z", RD) + `<circle cx="19" cy="26" r="4" fill="#fff4dc" stroke="${INK}" stroke-width="1.5"/>` + ln("M19 18V8M13 8h12", IR, 3) + ln("M26 36c8 4 14 2 18-4", "#23272e", 3.5) + sh("M41 24l6 0 2 8h-10z", GD) + `<circle cx="47" cy="12" r="7" fill="${PK}" stroke="${INK}" stroke-width="2"/>`),
  press: svg(sh("M6 40h52v4H6z", IR) + ln("M12 40V6M52 40V6", ST, 3.5) + sh("M8 4h48v5H8z", ST) + ln("M32 9v8", IR, 3) + sh("M16 17h32v7H16z", OR) + `<ellipse cx="32" cy="37" rx="13" ry="3" fill="${PK}" stroke="${INK}" stroke-width="2"/>` + ln("M50 30h10M60 30l-4-3M60 30l-4 3", INK, 2.2)),
  wobbler: svg(sh("M8 40h48v4H8z", IR) + ln("M16 40c-4-2 4-3 0-5s4-3 0-5M48 40c-4-2 4-3 0-5s4-3 0-5", ST, 2.5) + sh("M8 24q24-6 48 0v6H8z", "#5ee08a") + ln("M24 16q4-4 8 0t8 0", INK, 2) + ln("M34 12l8-9M42 3l-1 6M42 3l-6 1", INK, 2.5)),
  tube: svg(post(30, 30) + `<rect x="8" y="12" width="44" height="16" rx="8" fill="#6bd2ff" fill-opacity=".45" stroke="${BL}" stroke-width="2.5" transform="rotate(-12 30 20)"/>` + `<ellipse cx="20" cy="22" rx="6" ry="3" fill="${PK}" stroke="${INK}" stroke-width="1.5" transform="rotate(-12 30 20)"/>` + ln("M54 12l8-3M62 9l-5-2M62 9l-3 4", INK, 2.5)),
  w_glass: svg(blocks(22, 4, 2, 6, 10, 6.5, GL, ' fill-opacity=".8"') + ln("M27 12l4 6-3 5 5 7", "#ffffff", 1.6) + ln("M6 43h52", INK, 2.5)),
  w_crates: svg(
    [[11, 30], [25, 30], [39, 30], [18, 16], [32, 16], [25, 2]].map(([x, y]) => `<rect x="${x}" y="${y}" width="14" height="14" fill="${CR}" stroke="${INK}" stroke-width="2"/>` + ln(`M${x} ${y}l14 14M${x + 14} ${y}l-14 14`, "#a8743f", 1.4)).join("") + ln("M6 44h52", INK, 2.5)
  ),
  w_barrels: svg(
    [[12, 25], [26, 25], [19, 9]].map(([x, y]) => `<rect x="${x}" y="${y}" width="13" height="18" rx="3" fill="${BA}" stroke="${INK}" stroke-width="2"/>` + ln(`M${x} ${y + 6}h13M${x} ${y + 12}h13`, INK, 1.2)).join("") +
      ln("M44 26l12-10M56 16l-6 0M56 16l-1 6", INK, 2.5) + ln("M6 44h52", INK, 2.5)
  ),
  w_tower: svg(blocks(24, 2, 2, 7, 8, 5.8, BR) + ln("M6 43h52", INK, 2.5)),
  // The contraption pieces (contraption-1): a red plug on each says that it takes a wire
  button: svg(sh("M14 36h36v8H14z", GD) + sh("M22 26h20v10H22z", IR) + `<ellipse cx="32" cy="26" rx="12" ry="5" fill="${RD}" stroke="${INK}" stroke-width="2"/>` + ln("M44 14q8-8 16 0", RD, 2.5) + ci(60, 14, 3, RD)),
  weight: svg(ln("M10 43V4h26", IR, 3.5) + ln("M6 43h10", IR, 3) + ln("M36 4v6", INK, 2) + sh("M26 14h20l4 16H22z", IR) + `<circle cx="36" cy="22" r="3" fill="#fff4dc"/>` + ln("M36 33v8M36 41l-3-4M36 41l3-4", INK, 2.2)),
  seesaw: svg(sh("M28 44l4-12 4 12z", IR) + sh("M4 22l56 12-1 4L3 26z", WD) + `<path d="M48 30q5 6 12 2" fill="none" stroke="${OR}" stroke-width="3.5"/>` + sh("M6 8h12v12H6z", IR) + ln("M12 20v1", INK, 2) + ln("M50 22l8-14M58 8l-1 6M58 8l-5 3", INK, 2.5)),
  conveyor: svg(`<rect x="4" y="26" width="56" height="10" rx="5" fill="#23272e" stroke="${INK}" stroke-width="2"/>` + ci(10, 31, 3, ST) + ci(54, 31, 3, ST) + ln("M18 31h6M30 31h6M42 31h6", GD, 2.5) + ln("M14 36v8M50 36v8", IR, 3) + ln("M24 18h18M42 18l-4-3M42 18l-4 3")),
  zipline: svg(ln("M8 43V8M56 43V28", IR, 3) + ln("M8 8L56 28", INK, 2) + sh("M26 13h8v5h-8z", OR) + ln("M30 18v8", INK, 2) + ci(30, 30, 4, PK) + ln("M44 32l12 4M56 36l-6 1M56 36l-3-5", INK, 2.2)),
  ...ZONE_ICONS, // the places' own pieces (client/src/zone_pieces.js)
  track: svg(sh("M2 34h60v6H2z", "#19b8a6") + ln("M8 34v-6M20 34v-6M32 34v-6M44 34v-6M56 34v-6", INK, 2) + ln("M40 18h18M58 18l-4-4M58 18l-4 4")),
});

/** A piece's mark at the Shop's size (96 x 96): the same picture on a square. */
export function machineArt(key) {
  const k = String(key || "").replace(/^m_/, "");
  const s = MACHINE_ICONS[k] || MACHINE_ICONS.track;
  return s.replace('viewBox="0 0 64 46"', 'viewBox="-8 -20 80 86" class="rg-art"');
}
