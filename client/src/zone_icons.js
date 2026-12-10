/**
 * The tray's marks of the pieces that the places along his track open (server/range_zones.py),
 * in the style of client/src/machine_icons.js. No three.js here: Node can load it.
 */


const INK = "#2b211c";
const svg = (body) => `<svg viewBox="0 0 64 46" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${body}</svg>`;
const ln = (d, c = INK, w = 2.5) => `<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
const sh = (d, c) => `<path d="${d}" fill="${c}" stroke="${INK}" stroke-width="2" stroke-linejoin="round"/>`;
const ci = (x, y, r, c) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" stroke="${INK}" stroke-width="2"/>`;

export const ZONE_ICONS = Object.freeze({
  z_line: svg(ln("M8 44V14M56 44V14", "#a8743f", 3.5) + ln("M8 16q24 12 48 0", "#f4efe4", 2.5) + sh("M16 19h8v10h-8z", "#ff6b5c") + sh("M30 21h9v9h-9z", "#6bd2ff") + sh("M44 19h7v9h-7z", "#ffc233") + ln("M40 8l14-6M54 2l-6 0M54 2l-1 6")),
  z_pad: svg(`<ellipse cx="32" cy="36" rx="26" ry="7" fill="#2fae5a" stroke="${INK}" stroke-width="2"/>` + ln("M32 36l20-5", INK, 2) + ci(40, 30, 5, "#ff7fb0") + ln("M32 24V8M32 8l-4 4M32 8l4 4")),
  z_vent: svg(sh("M14 44l6-14h24l6 14z", "#b5532e") + `<ellipse cx="32" cy="30" rx="12" ry="3" fill="#ff8a3a" stroke="${INK}" stroke-width="1.5"/>` + ln("M24 24q-4-6 0-10t0-10M32 24q-4-6 0-10t0-10M40 24q-4-6 0-10t0-10", "#ff8a3a", 2.5)),
  z_magnet: svg(ln("M18 44V22", "#57463b", 3) + `<path d="M28 8a12 12 0 0 1 0 24" fill="none" stroke="#e2433a" stroke-width="8"/>` + sh("M22 4h7v8h-7zM22 28h7v8h-7z", "#d7dde6") + ln("M44 20h14M58 20l-4-3M58 20l-4 3") + ln("M8 20h6", "#b48cff", 2)),
  z_rod: svg(sh("M26 40h12v4H26z", "#57463b") + ln("M32 40V10", "#c98a4b", 3) + ci(32, 8, 4, "#d9a05b") + sh("M48 2l-8 14h6l-6 12 14-16h-7l5-10z", "#ffd21f")),
  z_cloud: svg(`<path d="M10 34a8 8 0 0 1 6-12 10 10 0 0 1 18-6 9 9 0 0 1 16 6 7 7 0 0 1 4 12z" fill="#ffffff" stroke="${INK}" stroke-width="2" stroke-linejoin="round"/>` + ln("M20 42h30M50 42l-4-3M50 42l-4 3")),
});
