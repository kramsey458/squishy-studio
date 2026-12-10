/**
 * The marks of his machine's pieces (the tray and the Shop's Machine shelves), drawn in code.
 * The same shapes and colours as the 3D pieces (client/src/machine_view.js).
 */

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

const svg = (body, vb = "0 0 64 46") => `<svg viewBox="${vb}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${body}</svg>`;
const ln = (d, c = INK, w = 2.5) => `<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
const sh = (d, c) => `<path d="${d}" fill="${c}" stroke="${INK}" stroke-width="2" stroke-linejoin="round"/>`;
const ci = (x, y, r, c) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" stroke="${INK}" stroke-width="2"/>`;
const post = (x, y) => ln(`M${x} ${y}V43`, IR, 3) + ln(`M${x - 6} 43h12`, IR, 3);

export const MACHINE_ICONS = Object.freeze({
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
  track: svg(sh("M2 34h60v6H2z", "#19b8a6") + ln("M8 34v-6M20 34v-6M32 34v-6M44 34v-6M56 34v-6", INK, 2) + ln("M40 18h18M58 18l-4-4M58 18l-4 4")),
});

/** A piece's mark at the Shop's size (96 x 96): the same picture on a square. */
export function machineArt(key) {
  const k = String(key || "").replace(/^m_/, "");
  const s = MACHINE_ICONS[k] || MACHINE_ICONS.track;
  return s.replace('viewBox="0 0 64 46"', 'viewBox="-8 -20 80 86" class="rg-art"');
}
