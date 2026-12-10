/**
 * The Range's interface: its pictures. Each one is an SVG that this file draws (no outside art).
 *
 * - ``glyph(name)``: a line mark for a control (one colour: the control's own text colour).
 * - ``itemArt(key, level)``: the picture of one tier of a shop item, in the colours that the item
 *   has in the play (range_view.js TIER_COL and LAUNCHER_TIER_COL, the wings of range_look/flight.js).
 * - ``blobArt(colour)``: one of Boop's materials.
 * - ``maskUrl(svg)``: a picture as a CSS mask (for a control of the page that keeps its own markup).
 */

import { UI } from "./ui_css.js";

const INK = UI.ink;
const svg = (box, body, cls = "") => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${box}"${cls ? ` class="${cls}"` : ""} aria-hidden="true">${body}</svg>`;

// ---------------------------------------------------------------------------
// Line marks (a 24 grid, round ends)
// ---------------------------------------------------------------------------

const GLYPHS = Object.freeze({
  back: '<path d="M14.5 5.5L8 12l6.5 6.5"/>',
  next: '<path d="M9.5 5.5L16 12l-6.5 6.5"/>',
  far: '<path d="M5.5 5.5L12 12l-6.5 6.5"/><path d="M12.5 5.5L19 12l-6.5 6.5"/>',
  replay: '<path d="M5 12a7 7 0 1 0 7-7 7.6 7.6 0 0 0-5.2 2.1L5 8.9"/><path d="M5 5v3.9h3.9"/><path d="M10.6 9.6v4.8l3.9-2.4z"/>',
  stages: '<path d="M6 21V4"/><path d="M6 5h12l-3 3.6 3 3.6H6"/>',
  shop: '<path d="M3.5 12.2V5.2a1.7 1.7 0 0 1 1.7-1.7h7l8.3 8.3a1.5 1.5 0 0 1 0 2.1l-6.4 6.4a1.5 1.5 0 0 1-2.1 0z"/><circle cx="8.2" cy="8.2" r="1.5"/>',
  kit: '<path d="M4 7h8M18.5 7H20M4 17h2.5M13 17h7"/><circle cx="15.2" cy="7" r="2.6"/><circle cx="9.8" cy="17" r="2.6"/>',
  sound: '<path d="M3.5 9.8v4.4h3.4l4.6 3.9V5.9L6.9 9.8z"/><path d="M15.2 9.3a3.8 3.8 0 0 1 0 5.4"/><path d="M17.9 6.6a7.6 7.6 0 0 1 0 10.8"/>',
  mute: '<path d="M3.5 9.8v4.4h3.4l4.6 3.9V5.9L6.9 9.8z"/><path d="M15.8 9.6l5 4.8M20.8 9.6l-5 4.8"/>',
  gear:
    '<circle cx="12" cy="12" r="6.1"/><circle cx="12" cy="12" r="2.1"/><path d="M12 2.6v3.3M12 18.1v3.3M2.6 12h3.3M18.1 12h3.3M5.4 5.4l2.3 2.3M16.3 16.3l2.3 2.3M5.4 18.6l2.3-2.3M16.3 7.7l2.3-2.3"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.3 9.4a2.8 2.8 0 1 1 4.2 2.4c-1 .6-1.5 1.2-1.5 2.3"/><path d="M12 17.3v.1"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2.4"/><path d="M8.2 10.5V7.6a3.8 3.8 0 0 1 7.6 0v2.9"/>',
  check: '<path d="M4.8 12.6l4.6 4.6L19.4 7"/>',
  medal: '<path d="M8.2 3l2.6 5.4M15.8 3l-2.6 5.4M8.2 3h7.6"/><circle cx="12" cy="14.6" r="6.2"/><path d="M12 12v5.2"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  boop: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.8v3.4M12 17.8v3.4M2.8 12h3.4M17.8 12h3.4"/>',
  power: '<path d="M13.2 2.8L5.6 13.4h5.2l-1 7.8 7.6-10.6h-5.2z"/>',
  sling: '<path d="M12 21v-7.5M12 13.5L6.6 4.4M12 13.5l5.4-9.1"/><path d="M6.6 4.4c1.6 4.2 9.2 4.2 10.8 0"/>',
  cannon: '<path d="M4.6 13.2l11.2-7 2.8 4.4-11.2 7z"/><circle cx="8.6" cy="17.4" r="3.2"/><path d="M17.2 8.4l2.4-1.5"/>',
  wing: '<path d="M3 15.5c5.5-.4 9-3.4 11-9.5 3.4 1 5.6 3.4 7 7-3 .2-4.2 1.4-5 3.2-2.4-.8-4 .2-5 1.6-2.2-1.4-4.8-1.6-8-2.3z"/>',
  armor: '<path d="M12 3l7.5 2.6v5.6c0 4.6-3 8-7.5 9.8-4.5-1.8-7.5-5.2-7.5-9.8V5.6z"/>',
  body: '<path d="M12 3.2c4.9 0 8.3 3.7 8.3 8.5 0 5.1-3.5 9.1-8.3 9.1s-8.3-4-8.3-9.1c0-4.8 3.4-8.5 8.3-8.5z"/><path d="M9 10.5v.1M15 10.5v.1M9.5 14.2c1.6 1.2 3.4 1.2 5 0"/>',
});

/** A line mark as an SVG string. It takes the colour of the text round it. */
export function glyph(name, cls = "rg-ic") {
  const g = GLYPHS[name] || GLYPHS.next;
  return svg("0 0 24 24", `<g fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">${g}</g>`, cls);
}

/** An SVG string as a CSS ``url(...)`` (a mask or a background). */
export function maskUrl(svgText) {
  return `url("data:image/svg+xml,${encodeURIComponent(svgText)}")`;
}

/** A line mark as a CSS mask. The element's colour fills it. */
export function glyphMask(name) {
  const g = GLYPHS[name] || GLYPHS.next;
  return maskUrl(svg("0 0 24 24", `<g fill="none" stroke="#000" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">${g}</g>`));
}

// ---------------------------------------------------------------------------
// Item pictures (a 96 grid: flat paint with an ink line)
// ---------------------------------------------------------------------------

const C = Object.freeze({
  oak: "#9a6a3c",
  oakDark: "#6f4a28",
  leather: "#6b4226",
  steel: "#8d99a6",
  steelLit: "#c3ccd4",
  enamel: "#2f6076",
  enamelLit: "#7fb1c2",
  brass: "#c99a35",
  canvas: "#f5e6c8",
  sail: "#38bdf8",
  skin: "#ff8a66",
  white: "#fff8ea",
  // range_view.js: the gear's tiers, and the launchers' bands and rings
  gear: ["#bfae90", "#f59e0b", "#2f6fd6", "#dfe6ee", "#7c3aed"],
  band: ["#dc2626", "#f59e0b", "#2f6fd6", "#dfe6ee", "#7c3aed"],
  comet: "#7c3aed",
  gold: "#facc15",
});

const shape = (d, fill, w = 3) => `<path d="${d}" fill="${fill}" stroke="${INK}" stroke-width="${w}" stroke-linejoin="round" stroke-linecap="round"/>`;
const stroke = (d, col, w, extra = "") => `<path d="${d}" fill="none" stroke="${col}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"${extra}/>`;
/** A thick line with an ink edge (a fork's arm, a band, a batten). */
const rod = (d, col, w) => stroke(d, INK, w + 5) + stroke(d, col, w);
const shine = (d) => stroke(d, "#ffffff", 3, ' stroke-opacity="0.55"');
/** A small gold star: the mark of the Comet set (the Comet Coil). */
const star = (cx, cy, r = 7) => {
  const pts = [];
  for (let i = 0; i < 10; i++) {
    const a = -Math.PI / 2 + (i * Math.PI) / 5;
    const q = i % 2 ? 0.45 * r : r;
    pts.push(`${(cx + q * Math.cos(a)).toFixed(1)} ${(cy + q * Math.sin(a)).toFixed(1)}`);
  }
  return `<path d="M${pts.join("L")}Z" fill="${C.gold}" stroke="${INK}" stroke-width="2" stroke-linejoin="round"/>`;
};
const TOP = 4; // the cannon's top tier (the Comet Coil)
const GEAR_TOP = 3; // the body gear's top tier

function slingArt(tier, long = false) {
  const t = Math.max(0, Math.min(2, tier));
  const band = C.band[long ? 3 : t];
  const bw = [4, 6, 8][t];
  const py = long ? 66 : 48;
  return (
    rod("M48 90V60", C.oak, 10) +
    rod("M48 62C42 50 28 46 26 20", C.oak, 9) +
    rod("M48 62C54 50 68 46 70 20", C.oak, 9) +
    stroke("M48 86V70", C.oakDark, 10, ' stroke-dasharray="3 4" stroke-linecap="butt"') +
    rod(`M26 22L48 ${py}L70 22`, band, bw) +
    (t >= 2 ? stroke(`M26 22L48 ${py}L70 22`, "#ffffff", 1.6, ' stroke-opacity="0.6"') : "") +
    `<ellipse cx="48" cy="${py}" rx="10" ry="6.5" fill="${C.leather}" stroke="${INK}" stroke-width="3"/>`
  );
}

function cannonArt(tier) {
  const t = Math.max(1, Math.min(TOP, tier));
  const hoops = [];
  const step = t > 3 ? 9 : 11;
  for (let i = 0; i < t; i++) hoops.push(`<rect x="${34 + step * i}" y="38" width="6" height="32" rx="2.5" fill="${t >= TOP ? C.comet : C.band[t - 1]}" stroke="${INK}" stroke-width="2.4"/>`);
  return (
    // The base: an oak block and an iron wheel
    shape("M20 84h50l-6-16H28z", C.oak) +
    `<g transform="rotate(-24 46 56)">` +
    // The spring at the breech
    stroke("M8 46l6 16 6-16 6 16", C.steelLit, 4) +
    shape("M26 40h44a8 8 0 0 1 8 8v12a8 8 0 0 1-8 8H26z", C.enamel) +
    shine("M32 46h34") +
    hoops.join("") +
    `<rect x="74" y="35" width="9" height="38" rx="3.5" fill="${C.enamelLit}" stroke="${INK}" stroke-width="3"/>` +
    `</g>` +
    `<circle cx="40" cy="78" r="12" fill="${C.steel}" stroke="${INK}" stroke-width="3"/><circle cx="40" cy="78" r="3.4" fill="${INK}"/>` +
    (t >= TOP ? star(72, 76, 8) : "")
  );
}

/** A slot with nothing in it (gear's "None"). */
function noneArt() {
  return `<circle cx="48" cy="48" r="27" fill="none" stroke="${INK}" stroke-opacity="0.38" stroke-width="3.4" stroke-dasharray="7 8" stroke-linecap="round"/>` + stroke("M33 63L63 33", INK, 3.4, ' stroke-opacity="0.38"');
}

function helmetArt(tier) {
  if (tier <= 0) return noneArt();
  const col = C.gear[Math.min(GEAR_TOP, tier)];
  if (tier === 1) {
    // A hard hat: a dome, a ridge and a brim
    return shape("M20 62a28 30 0 0 1 56 0z", col) + shape("M43 31h10v31H43z", C.white, 2.6) + shine("M27 52a21 21 0 0 1 9-15") + shape("M12 62h72v6a5 5 0 0 1-5 5H17a5 5 0 0 1-5-5z", col);
  }
  // A crash helmet: a full shell, a stripe and a visor's edge
  return (
    shape("M16 66a32 34 0 0 1 64 0v6a7 7 0 0 1-7 7H23a7 7 0 0 1-7-7z", col) +
    shape("M41 29.5a34 34 0 0 1 14 0V79H41z", C.gear[1], 2.6) +
    shine("M23 56a25 26 0 0 1 9-18") +
    shape("M56 58h24v9a4 4 0 0 1-4 4H56z", "#22303f", 2.6) +
    // The dome has a row of rivets at its edge
    (tier >= 3 ? [22, 31, 62, 71].map((x) => `<circle cx="${x}" cy="74" r="2" fill="${INK}"/>`).join("") : "")
  );
}

function vestArt(tier) {
  if (tier <= 0) return noneArt();
  const col = C.gear[Math.min(GEAR_TOP, tier)];
  const body = "M33 16l7 8h16l7-8 15 12-8 12v40H26V40l-8-12z";
  if (tier === 1) {
    return shape(body, col) + stroke("M26 50h44M26 62h44M48 26v54", INK, 2, ' stroke-opacity="0.45"') + shine("M31 30l4 6");
  }
  return (
    shape(body, col) +
    shape("M34 40h28v24a14 14 0 0 1-28 0z", tier >= 3 ? C.enamelLit : C.steelLit, 2.6) +
    stroke("M26 70h44", INK, 2.4, ' stroke-opacity="0.5"') +
    `<rect x="43" y="66" width="10" height="8" rx="2" fill="${C.gear[1]}" stroke="${INK}" stroke-width="2.4"/>` +
    // The shell has two ribs on its plate
    (tier >= 3 ? stroke("M38 50h20M40 58h16", INK, 2.2, ' stroke-opacity="0.55"') : shine("M40 46h10"))
  );
}

function kneeArt(tier) {
  if (tier <= 0) return noneArt();
  const col = C.gear[Math.min(GEAR_TOP, tier)];
  const pad = (x) =>
    stroke(`M${x - 17} 38h34M${x - 17} 62h34`, INK, 9) +
    stroke(`M${x - 17} 38h34M${x - 17} 62h34`, C.leather, 4.5) +
    `<rect x="${x - 13}" y="27" width="26" height="46" rx="12" fill="${col}" stroke="${INK}" stroke-width="3"/>` +
    (tier >= 3
      ? // A piston: a rod and its cap
        stroke(`M${x} 36v22`, INK, 7) + stroke(`M${x} 36v22`, C.steel, 3.4) + `<rect x="${x - 7}" y="56" width="14" height="9" rx="2.5" fill="${C.brass}" stroke="${INK}" stroke-width="2.2"/>`
      : tier === 2
        ? stroke(`M${x - 6} 40l12 5-12 5 12 5-12 5`, C.steelLit, 3)
        : stroke(`M${x - 5} 40v20M${x + 5} 40v20`, INK, 2, ' stroke-opacity="0.4"'));
  return pad(28) + pad(68);
}

function glideArt(tier) {
  const boop = `<ellipse cx="48" cy="58" rx="9" ry="13" fill="${C.skin}" stroke="${INK}" stroke-width="3"/><circle cx="48" cy="38" r="11" fill="${C.skin}" stroke="${INK}" stroke-width="3"/>`;
  if (tier <= 0) {
    // Bare: his arms and legs spread
    return rod("M40 54L20 44M56 54L76 44M43 68L34 84M53 68L62 84", C.skin, 6) + boop;
  }
  const paper = tier === 1;
  const sail = paper ? C.canvas : tier >= 3 ? C.comet : C.sail;
  const frame = paper ? C.oak : tier >= 3 ? C.gold : C.brass;
  const span = paper ? 36 : tier >= 3 ? 46 : 43;
  const wing = (s) => {
    const x = (v) => 48 + s * v;
    const d = `M${x(5)} 40C${x(0.5 * span)} 32 ${x(0.9 * span)} 34 ${x(span)} 42L${x(span - 4)} 50Q${x(0.75 * span)} 50 ${x(0.7 * span)} 58Q${x(0.5 * span)} 56 ${x(0.42 * span)} 66Q${x(0.22 * span)} 62 ${x(5)} 70Z`;
    return shape(d, sail) + stroke(`M${x(0.42 * span)} 40L${x(0.42 * span)} 64M${x(0.7 * span)} 38L${x(0.7 * span)} 56`, frame, 2.6) + stroke(`M${x(5)} 40C${x(0.5 * span)} 32 ${x(0.9 * span)} 34 ${x(span)} 42`, frame, 3.4);
  };
  return wing(-1) + wing(1) + boop;
}

/** One of Boop's materials: a soft lump of ``colour``. */
export function blobArt(colour) {
  return svg(
    "0 0 24 24",
    `<path d="M12 2.8c5.2 0 9 3.6 9 8.7 0 5.4-3.7 9.7-9 9.7s-9-4.3-9-9.7c0-5.1 3.8-8.7 9-8.7z" fill="${colour}" stroke="${INK}" stroke-width="1.8"/><path d="M7.2 9.2c.7-1.8 2-2.9 3.8-3.3" fill="none" stroke="#fff" stroke-opacity="0.7" stroke-width="1.8" stroke-linecap="round"/>`,
    "rg-ic rg-blob"
  );
}

// The toys' marks in the tray: the same shapes and colours as on the course (blue lifts, orange
// bounces, the foam's pink is soft)
export const TOY_ICONS = {
  fan: `<svg viewBox="0 0 52 38"><rect x="6" y="30" width="40" height="5" rx="2" fill="#343c47"/><rect x="4" y="33" width="44" height="3" rx="1.5" fill="#4aa3ea"/>
    <g fill="none" stroke="#4aa3ea" stroke-width="3" stroke-linecap="round"><path d="M16 27c-3-5 3-9 0-15"/><path d="M26 27c-3-5 3-9 0-17"/><path d="M36 27c-3-5 3-9 0-15"/></g>
    <g fill="#4aa3ea"><path d="M12 13l4-6 4 6z"/><path d="M22 11l4-6 4 6z"/><path d="M32 13l4-6 4 6z"/></g></svg>`,
  pad: `<svg viewBox="0 0 52 38"><path d="M8 34h34V31L8 17z" fill="#7d5230"/><path d="M7 15l37 15v4L7 19z" fill="#f47a1c"/>
    <g fill="none" stroke="#f47a1c" stroke-width="3" stroke-linecap="round"><path d="M28 18l8-12"/></g><path d="M31 6l8-2-1 8z" fill="#f47a1c"/></svg>`,
  mattress: `<svg viewBox="0 0 52 38"><rect x="3" y="31" width="46" height="4" rx="2" fill="#2b3038"/><rect x="5" y="17" width="20" height="15" rx="5" fill="#dba9bb"/>
    <rect x="27" y="17" width="20" height="15" rx="5" fill="#dba9bb"/><path d="M24 6c0 5 0 6 0 9" stroke="#78685a" stroke-width="2.5" stroke-linecap="round"/>
    <path d="M19 9l5 6 5-6" fill="none" stroke="#78685a" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  spring: `<svg viewBox="0 0 52 38"><rect x="6" y="32" width="40" height="4" rx="2" fill="#2b3038"/>
    <path d="M13 31l8-3-8-3 8-3-8-3 8-3M31 31l8-3-8-3 8-3-8-3 8-3" fill="none" stroke="#596675" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
    <rect x="7" y="11" width="38" height="5" rx="2" fill="#596675"/><rect x="9" y="8" width="34" height="4" rx="2" fill="#f47a1c"/>
    <path d="M26 6V1M23 3.5l3-3 3 3" fill="none" stroke="#f47a1c" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  balloons: `<svg viewBox="0 0 52 38"><g fill="none" stroke="#9a917c" stroke-width="1.4"><path d="M26 37L17 20M26 37V17M26 37l9-17"/></g>
    <ellipse cx="17" cy="13" rx="7" ry="8.5" fill="#4aa3ea"/><ellipse cx="35" cy="13" rx="7" ry="8.5" fill="#2f6076"/>
    <ellipse cx="26" cy="9" rx="7.5" ry="9" fill="#7fb1c2"/><ellipse cx="23.5" cy="5.5" rx="2" ry="3" fill="#fff" opacity=".5"/></svg>`,
  rocket: `<svg viewBox="0 0 52 38"><path d="M14 29l-6 5 2-8z" fill="#596675"/><path d="M14 29l8 1-3 6z" fill="#596675"/>
    <rect x="13" y="10" width="11" height="26" rx="3" transform="rotate(45 26 19)" fill="#e4dcc6"/>
    <path d="M36 5l9-3-3 9z" fill="#9c4a36"/><path d="M31 13l5 5" stroke="#9c4a36" stroke-width="3"/>
    <path d="M12 30l-7 7M15 33l-5 5" stroke="#ffa13a" stroke-width="3" stroke-linecap="round"/></svg>`,
};

/** A toy's picture on its Toys shelf: ``n`` of its mark, one behind the other (1 to 3). */
function toyArt(key, n) {
  const inner = String(TOY_ICONS[key] || "").replace(/^<svg[^>]*>/, "").replace(/<\/svg>\s*$/, "");
  const k = Math.max(1, Math.min(3, Math.round(Number(n) || 1)));
  const places = { 1: [[8, 19, 80]], 2: [[2, 8, 62], [32, 40, 62]], 3: [[0, 2, 54], [21, 22, 54], [42, 42, 54]] }[k];
  return places.map(([x, y, w]) => `<svg x="${x}" y="${y}" width="${w}" height="${(w * 38) / 52}" viewBox="0 0 52 38">${inner}</svg>`).join("");
}

/** The launch rail (the Far Field): a ramp on posts, longer and steeper with each tier, with its sled. */
function railArt(tier) {
  if (tier <= 0) return noneArt();
  const col = ["#22b3a6", "#22b3a6", "#f2b01e", C.comet][Math.min(3, tier)];
  const top = [0, 52, 38, 22][Math.min(3, tier)]; // the height of the rail's far end in the picture
  const y = (x) => 78 - ((x - 12) / 72) * (78 - top);
  const posts = [36, 60, 84].map((x) => stroke(`M${x} ${y(x) + 3}V84`, INK, 3.4)).join("");
  const sled = `<circle cx="50" cy="${y(50) - 7}" r="7" fill="${C.skin}" stroke="${INK}" stroke-width="3"/>`;
  return (
    stroke("M8 84h80", INK, 3, ' stroke-opacity="0.35"') +
    posts +
    rod(`M12 78L84 ${top}`, col, 5) +
    sled +
    (tier >= 3 ? star(80, top - 10, 6) : "") +
    stroke(`M30 ${y(30) - 12}l-10 4M34 ${y(34) - 20}l-12 5`, INK, 2.4, ' stroke-opacity="0.45"')
  );
}

// The poses (the Moves shelf): his body in the pose, in one plain shape
const poseArt = (key) => {
  if (key === "spread") {
    // A star: arms and legs out
    return shape("M48 14l9 22 23-6-14 19 14 19-23-6-9 22-9-22-23 6 14-19-14-19 23 6z", C.skin) + shine("M40 40q8-6 16 0");
  }
  if (key === "ball") {
    return shape("M48 22a26 26 0 1 0 .1 0z", C.skin) + shine("M34 40q8-12 22-10") + stroke("M22 82h52", INK, 4) + stroke("M30 70l-8 8M66 70l8 8", C.gold, 4);
  }
  if (key === "brace") {
    // A stiff body, head first, and the hit lines at his head
    return shape("M18 40h52a10 10 0 0 1 0 20H18a8 8 0 0 1 0-20z", C.gear[1]) + stroke("M82 34v32M88 40v20", INK, 4) + shine("M26 46h30");
  }
  // The balloon: a big round body with a knot
  return shape("M48 12c20 0 30 14 30 30S66 74 48 74 18 58 18 42 28 12 48 12z", C.sail) + shape("M44 74l4 8 4-8z", C.sail) + shine("M32 34q6-12 18-12");
};

const ART = Object.freeze({
  pose_spread: () => poseArt("spread"),
  pose_ball: () => poseArt("ball"),
  pose_brace: () => poseArt("brace"),
  pose_air: () => poseArt("air"),
  sling: (lv) => slingArt(Math.min(lv, 2), lv >= 3), // tier 3: the Long Band
  sling_long: (lv) => slingArt(2, lv >= 1),
  cannon: (lv) => cannonArt(lv),
  helmet: helmetArt,
  chestpad: vestArt,
  kneepads: kneeArt,
  glide: glideArt,
  rail: railArt,
  // The booster (flight gear): the Pocket Rocket one rocket, the Twin Rocket two, the Comet a star more
  booster: (lv) => (lv <= 0 ? noneArt() : toyArt("rocket", Math.min(2, lv)) + (lv >= 3 ? star(80, 18, 8) : "")),
  // The toys (the Toys shelf): the level is the count to draw
  fan: (n) => toyArt("fan", n),
  pad: (n) => toyArt("pad", n),
  mattress: (n) => toyArt("mattress", n),
  spring: (n) => toyArt("spring", n),
  balloons: (n) => toyArt("balloons", n),
  rocket: (n) => toyArt("rocket", n),
});

/** True when ``key`` has a picture of its own. */
export function hasArt(key) {
  return Boolean(ART[key]);
}

/** The picture of tier ``level`` of the shop item ``key`` (an SVG string). An item with no picture gets a plain crate. */
export function itemArt(key, level = 0) {
  const lv = Math.max(0, Math.round(Number(level) || 0));
  const draw = ART[key];
  const body = draw ? draw(lv) : shape("M20 34l28-12 28 12v34L48 80 20 68z", C.oak) + stroke("M20 34l28 12 28-12M48 46v34", INK, 3);
  return svg("0 0 96 96", body, "rg-art");
}
