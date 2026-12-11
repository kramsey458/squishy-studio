/**
 * The read-out on the run card: the pictures of client/src/hurt_readout.js (WHAT, WHERE, WHY).
 *
 * - The figure: Boop from the front. Each part has the colour of its load (fine, bruised, near its
 *   limit, hurt). A knocked-out Boop has crossed eyes. A broken limb bends the wrong way. A torn limb
 *   lies apart from his body, and a dashed line shows where it was. The gear that he wore is on it
 *   in slate (a colour on his body is always its load). A number marks each part that has a row.
 * - A row for each of the worst hurts: the number, the part and its state; a picture of what he hit
 *   (the surface, turned as he met it, with an arrow for his way in) and its name and his speed; the
 *   load against the part's limit as a bar with a mark at the limit; the part's cover.
 * - The strip: the course from the side, his path, the goal, and a numbered mark at each hurt. A miss
 *   shows the gap to the goal, or where he went past it.
 * - A miss's row: the goal's picture, what happened in one plain line, and one bar on one scale:
 *   his hit against the goal's need, or how far he came against where the goal stands. A failed
 *   try with no hurt always says what happened (the owner's rule: no "what is happening?").
 *
 * It draws on the card only: no text and no number over the play space. It plays no sound and moves
 * no camera. The CSS is in this file (the Shop and the gauge keep theirs in their own files too).
 */

import { BAND_WORDS, KEY_BANDS, KEY_WORDS, isHurtBand, missLabel } from "./hurt_readout.js";
import { UI } from "./range_look/ui_css.js";
import { MATERIALS } from "./range_look/palette.js";
import { itemArt } from "./range_look/ui_icons.js";
import { cardMeters, goalIcon } from "./range_meters.js";

const INK = UI.ink;
const hex = (n) => `#${Number(n).toString(16).padStart(6, "0")}`;

/** The colours of the bands (warm as the part's own warmth in the play: range_look/boop.js). */
export const BAND_COL = Object.freeze({
  fine: "#f3e7cc",
  bruised: "#f7c95c",
  near: "#ef8a2e",
  ko: UI.hurt,
  broken: UI.hurt,
  torn: UI.hurt,
  hurt: UI.hurt,
});
/** The gear on the figure: one slate for each tier, so that a colour on his body is always its load
 * (the tier 1 gear's amber read as a load). The row's cover line shows the tier's own picture. */
const GEAR_INK = "#56616d";
/** The colours of the ground bands of the Far Field and of the lane. */
const GROUND_COL = Object.freeze({
  lane: "#a9aba8",
  pond: "#4aa3ea",
  meadow: "#7cc35f",
  ice: "#cfeaf5",
  jelly: "#f29bc0",
  turf: "#5aa04a",
  yard: "#6fb553",
  lawn: "#6fb553",
});

const CSS = `
.rg-card[data-wide="1"]{width:min(400px,calc(100vw - 32px))}
.hr{display:block;margin:0 0 12px}
.hr[hidden],.hr [hidden]{display:none!important}
.hr-top{display:flex;gap:10px;align-items:flex-start}
.hr-fig{flex:0 0 92px;display:flex;flex-direction:column;align-items:center;gap:4px}
.hr-fig svg{width:92px;height:auto;display:block;overflow:visible}
.hr-key{display:grid;grid-template-columns:1fr 1fr;gap:2px 6px;font:700 10.5px/1.15 var(--rg-font);color:var(--rg-dim);white-space:nowrap}
.hr-key span{display:inline-flex;align-items:center;gap:3px}
.hr-key i{display:inline-block;width:9px;height:9px;border-radius:3px;border:1.2px solid ${INK}}
.hr-rows{flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:8px}
.hr-row{display:flex;gap:7px;align-items:flex-start;padding:6px 7px 7px 6px;border-radius:11px;background:var(--rg-paper2)}
.hr-num{flex:0 0 auto;width:19px;height:19px;border-radius:50%;display:grid;place-items:center;background:${INK};color:var(--rg-chalk);font:800 11.5px/1 var(--rg-font);margin-top:1px}
.hr-main{flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:3px}
.hr-what{display:flex;align-items:baseline;gap:6px;flex-wrap:wrap}
.hr-what b{font:800 14.5px/1.15 var(--rg-font);color:var(--rg-ink)}
.hr-state{font:800 11.5px/1 var(--rg-font);padding:3px 6px;border-radius:7px;color:${INK}}
.hr-row[data-band="ko"] .hr-state,.hr-row[data-band="broken"] .hr-state,.hr-row[data-band="torn"] .hr-state{color:#fff}
.hr-by{display:flex;align-items:center;gap:6px;font:700 12.5px/1.2 var(--rg-font);color:var(--rg-ink);min-width:0}
.hr-by svg{flex:0 0 auto;width:30px;height:30px;display:block}
.hr-by .hr-word{min-width:0}
.hr-speed,.hr-pose{color:var(--rg-dim);white-space:nowrap;font-variant-numeric:tabular-nums}
.hr-load{display:flex;align-items:center;gap:7px}
.hr-bar{position:relative;flex:1 1 auto;height:10px;border-radius:5px;background:rgba(43,33,28,0.12);overflow:visible}
.hr-bar i{position:absolute;left:0;top:0;bottom:0;border-radius:5px}
.hr-bar em{position:absolute;top:-4px;bottom:-4px;width:2.5px;margin-left:-1.25px;background:${INK};border-radius:1px}
.hr-bar small{position:absolute;bottom:13px;transform:translateX(-50%);font:800 9.5px/1 var(--rg-font);color:var(--rg-dim);letter-spacing:0.03em;white-space:nowrap}
.hr-load b{flex:0 0 auto;min-width:40px;text-align:right;font:800 13.5px/1 var(--rg-font);font-variant-numeric:tabular-nums}
.hr-row[data-band="ko"] .hr-load b,.hr-row[data-band="broken"] .hr-load b,.hr-row[data-band="torn"] .hr-load b{color:${UI.hurt}}
.hr-row.first .hr-load{margin-top:9px}
.hr-cover{display:flex;align-items:center;gap:5px;font:700 11.5px/1.2 var(--rg-font);color:var(--rg-dim)}
.hr-cover svg{width:20px;height:20px;flex:0 0 auto}
.hr-strip{margin:10px 0 0;border-radius:11px;background:var(--rg-paper2);padding:4px 0;display:flex;justify-content:center}
.hr-miss{display:flex;gap:9px;align-items:flex-start;padding:8px 10px 8px 8px;border-radius:11px;background:var(--rg-paper2)}
.hr-miss-ic{flex:0 0 auto;width:30px;height:30px;margin-top:1px}
.hr-miss-ic svg{width:30px;height:30px;display:block}
.hr-miss-main{flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:6px}
.hr-miss-main b{font:800 14px/1.25 var(--rg-font);color:var(--rg-ink)}
.hr-mbar{position:relative;height:12px;border-radius:6px;background:rgba(43,33,28,0.12)}
.hr-mbar i{position:absolute;left:0;top:0;bottom:0;border-radius:6px;background:#8a7a68}
.hr-mbar em{position:absolute;top:-4px;bottom:-4px;width:4px;margin-left:-2px;border-radius:2px;background:${UI.go};box-shadow:0 0 0 1px rgba(255,255,255,0.85)}
.hr-mtext{display:flex;justify-content:space-between;gap:8px;font:700 11.5px/1.1 var(--rg-font);color:var(--rg-dim);font-variant-numeric:tabular-nums}
.hr-mtext span:first-child{color:var(--rg-ink)}
.hr-strip svg{display:block;max-width:100%;height:auto}
`;

let cssDone = false;
function addCss() {
  if (cssDone || typeof document === "undefined") return;
  cssDone = true;
  const st = document.createElement("style");
  st.id = "hurt-readout-css";
  st.textContent = CSS;
  document.head.appendChild(st);
}

// ---------------------------------------------------------------------------
// The figure
// ---------------------------------------------------------------------------

/** The figure's parts: a head, a chest, hips (ellipses) and four limbs (a line from root to end). */
const FIG = Object.freeze({
  head: { c: [50, 28], r: 20 },
  torso: { c: [50, 63], rx: 18.5, ry: 15 },
  pelvis: { c: [50, 86], rx: 16.5, ry: 9.5 },
  // His right is on the left of the picture: he faces the player
  arm_r: { a: [34, 57], b: [15, 82], w: 10.5 },
  arm_l: { a: [66, 57], b: [85, 82], w: 10.5 },
  leg_r: { a: [42, 93], b: [38, 121], w: 12 },
  leg_l: { a: [58, 93], b: [62, 121], w: 12 },
});

const f1 = (v) => (Math.round(v * 10) / 10).toString();

function limbPath(a, b, bend = 0) {
  if (!bend) return `M${f1(a[0])} ${f1(a[1])}L${f1(b[0])} ${f1(b[1])}`;
  // A broken limb bends the wrong way at its middle
  const mx = 0.5 * (a[0] + b[0]);
  const my = 0.5 * (a[1] + b[1]);
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const L = Math.hypot(dx, dy) || 1;
  const kx = mx + (-dy / L) * bend;
  const ky = my + (dx / L) * bend;
  return `M${f1(a[0])} ${f1(a[1])}L${f1(kx)} ${f1(ky)}L${f1(b[0])} ${f1(b[1])}`;
}

function limbSvg(part, band) {
  const g = FIG[part];
  const col = BAND_COL[band] || BAND_COL.fine;
  const out = [];
  let a = g.a;
  let b = g.b;
  if (band === "torn") {
    // The place where it was, and the limb apart from his body
    out.push(`<path d="${limbPath(a, b)}" fill="none" stroke="${INK}" stroke-opacity="0.45" stroke-width="${g.w + 2}" stroke-linecap="round" stroke-dasharray="2.5 3"/>`);
    out.push(`<path d="${limbPath(a, b)}" fill="none" stroke="#fbf1da" stroke-width="${g.w - 1.5}" stroke-linecap="round"/>`);
    const side = a[0] < 50 ? -1 : 1;
    const ox = side * 9;
    const oy = part.startsWith("leg") ? 9 : 6;
    const rot = side * (part.startsWith("leg") ? 18 : 26);
    const cx = 0.5 * (a[0] + b[0]);
    const cy = 0.5 * (a[1] + b[1]);
    out.push(`<g transform="translate(${ox} ${oy}) rotate(${rot} ${f1(cx)} ${f1(cy)})">`);
    out.push(`<path d="${limbPath(a, b)}" fill="none" stroke="${INK}" stroke-width="${g.w + 3}" stroke-linecap="round"/>`);
    out.push(`<path d="${limbPath(a, b)}" fill="none" stroke="${col}" stroke-width="${g.w}" stroke-linecap="round"/>`);
    out.push(`</g>`);
    // The stump at the root
    out.push(`<circle cx="${f1(a[0])}" cy="${f1(a[1])}" r="${f1(0.45 * g.w)}" fill="${UI.hurt}" stroke="${INK}" stroke-width="1.6"/>`);
    return out.join("");
  }
  const bend = band === "broken" ? (a[0] < 50 ? 7 : -7) : 0;
  out.push(`<path d="${limbPath(a, b, bend)}" fill="none" stroke="${INK}" stroke-width="${g.w + 3}" stroke-linecap="round" stroke-linejoin="round"/>`);
  out.push(`<path d="${limbPath(a, b, bend)}" fill="none" stroke="${col}" stroke-width="${g.w}" stroke-linecap="round" stroke-linejoin="round"/>`);
  if (band === "broken") {
    // A crack at the bend
    const mx = 0.5 * (a[0] + b[0]) + (a[0] < 50 ? 4 : -4);
    const my = 0.5 * (a[1] + b[1]);
    out.push(`<path d="M${f1(mx - 4)} ${f1(my - 2)}l2.6 2.4-2 1.6 3 2.4" fill="none" stroke="#fff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>`);
  }
  return out.join("");
}

function trunkSvg(part, band) {
  const g = FIG[part];
  const col = BAND_COL[band] || BAND_COL.fine;
  let s = `<ellipse cx="${g.c[0]}" cy="${g.c[1]}" rx="${g.rx}" ry="${g.ry}" fill="${col}" stroke="${INK}" stroke-width="2.4"/>`;
  if (band === "ko") {
    // A crushed part: a crack across it
    const x = g.c[0];
    const y = g.c[1];
    s += `<path d="M${x - 9} ${y - 3}l4 4 3-5 4 6 3-4 4 3" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`;
  }
  return s;
}

function headSvg(band, knocked) {
  const g = FIG.head;
  const col = BAND_COL[band] || BAND_COL.fine;
  const [x, y] = g.c;
  let s = `<circle cx="${x}" cy="${y}" r="${g.r}" fill="${col}" stroke="${INK}" stroke-width="2.4"/>`;
  if (knocked) {
    // Knocked out: crossed eyes and a slack mouth
    const eye = (ex) => `<path d="M${ex - 3.2} ${y + 1.8}l6.4 6.4M${ex + 3.2} ${y + 1.8}l-6.4 6.4" stroke="${INK}" stroke-width="2.2" stroke-linecap="round"/>`;
    s += eye(x - 7) + eye(x + 7);
    s += `<path d="M${x - 5} ${y + 14}q2.5-2.4 5 0t5 0" fill="none" stroke="${INK}" stroke-width="1.8" stroke-linecap="round"/>`;
  } else {
    s += `<circle cx="${x - 7}" cy="${y + 5}" r="2.4" fill="${INK}"/><circle cx="${x + 7}" cy="${y + 5}" r="2.4" fill="${INK}"/>`;
    s += `<path d="M${x - 4.5} ${y + 12.5}q4.5 3 9 0" fill="none" stroke="${INK}" stroke-width="1.8" stroke-linecap="round"/>`;
  }
  return s;
}

/** The gear on the figure: a cap, a vest and knee pads in slate. */
function gearSvg(parts) {
  const out = [];
  const tier = (p) => Math.max(0, Number(parts[p]?.cover?.tier) || 0);
  const col = () => GEAR_INK;
  const th = tier("head");
  if (th > 0) {
    const [x, y] = FIG.head.c;
    const r = FIG.head.r;
    // A cap over the top of his head, with a brim
    out.push(`<path d="M${x - r - 1.5} ${y - 1}a${r + 1.5} ${r + 1.5} 0 0 1 ${2 * r + 3} 0z" fill="${col(th)}" stroke="${INK}" stroke-width="2.2" stroke-linejoin="round"/>`);
    out.push(`<path d="M${x - r - 4} ${y - 1}h${2 * r + 8}" stroke="${INK}" stroke-width="2.6" stroke-linecap="round"/>`);
    out.push(`<path d="M${x - r - 3} ${y - 1}h${2 * r + 6}" stroke="${col(th)}" stroke-width="1.2" stroke-linecap="round"/>`);
  }
  const tc = tier("torso");
  if (tc > 0) {
    // A vest round the chest and the hips
    const t = FIG.torso;
    const p = FIG.pelvis;
    const d = `M${t.c[0] - t.rx + 1} ${t.c[1] - 4}C${t.c[0] - t.rx} ${t.c[1] - t.ry - 2} ${t.c[0] + t.rx} ${t.c[1] - t.ry - 2} ${t.c[0] + t.rx - 1} ${t.c[1] - 4}L${p.c[0] + p.rx - 1} ${p.c[1] + 1}C${p.c[0] + p.rx - 3} ${p.c[1] + p.ry + 2} ${p.c[0] - p.rx + 3} ${p.c[1] + p.ry + 2} ${p.c[0] - p.rx + 1} ${p.c[1] + 1}Z`;
    out.push(`<path d="${d}" fill="none" stroke="${INK}" stroke-width="6.4" stroke-linejoin="round" stroke-opacity="0.9"/>`);
    out.push(`<path d="${d}" fill="none" stroke="${col(tc)}" stroke-width="3.6" stroke-linejoin="round"/>`);
  }
  const tl = tier("leg_l");
  if (tl > 0) {
    for (const p of ["leg_l", "leg_r"]) {
      if (parts[p]?.band === "torn") continue;
      const g = FIG[p];
      const x = 0.5 * (g.a[0] + g.b[0]);
      const y = 0.5 * (g.a[1] + g.b[1]) + 2;
      out.push(`<rect x="${f1(x - 7.5)}" y="${f1(y - 5)}" width="15" height="10" rx="4" fill="${col(tl)}" stroke="${INK}" stroke-width="2"/>`);
    }
  }
  return out.join("");
}

/** Where a part's number sits on the figure. */
function badgeAt(part, band) {
  const g = FIG[part];
  if (g.c) return part === "head" ? [g.c[0] + 15, g.c[1] - 15] : [g.c[0] + (part === "torso" ? 0 : 0), g.c[1]];
  let x = 0.5 * (g.a[0] + g.b[0]);
  let y = 0.5 * (g.a[1] + g.b[1]);
  if (band === "torn") {
    const side = g.a[0] < 50 ? -1 : 1;
    x += side * 9;
    y += part.startsWith("leg") ? 9 : 6;
  }
  return [x, y];
}

/** The figure as an SVG string. ``fig``: the model's figure. */
export function figureSvg(fig) {
  const parts = fig?.parts || {};
  const band = (p) => parts[p]?.band || "fine";
  const knocked = ["head", "torso", "pelvis"].some((p) => band(p) === "ko");
  const body = [
    limbSvg("leg_r", band("leg_r")),
    limbSvg("leg_l", band("leg_l")),
    limbSvg("arm_r", band("arm_r")),
    limbSvg("arm_l", band("arm_l")),
    trunkSvg("pelvis", band("pelvis")),
    trunkSvg("torso", band("torso")),
    headSvg(band("head"), knocked),
    gearSvg(parts),
  ];
  const badges = [];
  const seen = new Set();
  for (const [p, n] of Object.entries(fig?.badges || {})) {
    const [x, y] = badgeAt(p, band(p));
    badges.push(`<g class="hr-badge" data-part="${p}"><circle cx="${f1(x)}" cy="${f1(y)}" r="7.2" fill="${INK}" stroke="#fff4dc" stroke-width="1.6"/><text x="${f1(x)}" y="${f1(y + 3.6)}" text-anchor="middle" font-size="10.5" font-weight="800" fill="#fff4dc" font-family="ui-rounded,'Segoe UI',system-ui,sans-serif">${n}</text></g>`);
    seen.add(p);
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 134" aria-hidden="true">${body.join("")}${badges.join("")}</svg>`;
}

// ---------------------------------------------------------------------------
// The surface: what he hit
// ---------------------------------------------------------------------------

/** The fill and the marks of a surface's material (palette.js MATERIALS and the ground bands). */
function matFill(mat) {
  if (GROUND_COL[mat]) return { base: GROUND_COL[mat], line: "", lit: "#ffffff" };
  if (mat === "debris") return { base: hex(MATERIALS.brick.base), line: "", lit: hex(MATERIALS.brick.lit) };
  const m = MATERIALS[mat] || MATERIALS.concrete;
  return { base: hex(m.base), line: hex(m.shade), lit: hex(m.lit) };
}

/** The pattern of a material on a slab of length L (along x) and thickness T (y from 0 to T). */
function matMarks(mat, L, T) {
  const m = matFill(mat);
  const st = (d, w = 1.1, col = m.line || INK, op = 0.55) => `<path d="${d}" fill="none" stroke="${col}" stroke-width="${w}" stroke-opacity="${op}" stroke-linecap="round"/>`;
  const h = L / 2;
  if (mat === "brick") return st(`M${-h} ${T / 2}H${h}M${-h / 2} 0V${T / 2}M${h / 3} 0V${T / 2}M${-h / 6} ${T / 2}V${T}M${(2 * h) / 3} ${T / 2}V${T}`, 1.2, "#f3dcc8", 0.9);
  if (mat === "glass") return st(`M${-h / 2} ${T - 1}l3-${T - 2}M${-h / 5} ${T - 1}l2-${T / 2}`, 1.3, "#ffffff", 0.9);
  if (mat === "wood") return st(`M${-h} ${T / 3}H${h}M${-h} ${(2 * T) / 3}H${h}`, 1);
  if (mat === "cardboard") return st(`M${-h} ${T / 2}q2-3 4 0t4 0 4 0 4 0 4 0 4 0`, 1);
  if (mat === "steel") return `<circle cx="${-h + 3}" cy="${T / 2}" r="1.1" fill="${m.lit}"/><circle cx="${h - 3}" cy="${T / 2}" r="1.1" fill="${m.lit}"/>`;
  if (mat === "foam") return `<circle cx="${-h / 2}" cy="${T / 2}" r="1" fill="#fff" fill-opacity="0.7"/><circle cx="0" cy="${T / 3}" r="1" fill="#fff" fill-opacity="0.7"/><circle cx="${h / 2}" cy="${(2 * T) / 3}" r="1" fill="#fff" fill-opacity="0.7"/>`;
  if (mat === "pond") return st(`M${-h + 1} ${T / 2}q2-2 4 0t4 0 4 0 4 0 4 0`, 1.2, "#ffffff", 0.85);
  if (mat === "ice") return st(`M${-h / 2} ${T - 1}l3-${T - 2}`, 1.2, "#ffffff", 0.9);
  if (mat === "lane" || mat === "concrete") return st(`M${-h / 3} 0V${T}M${h / 3} 0V${T}`, 0.9, INK, 0.25);
  return "";
}

/**
 * A picture of what he hit: the surface as a slab turned as he met it (``n``: the push of the surface
 * on him, a unit [x, y] with y up), its material, and an ink arrow for his way into it. The launcher
 * and a stretch have pictures of their own. A 32 grid.
 */
export function surfaceSvg(surface, n) {
  const sv = (body) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" aria-hidden="true">${body}</svg>`;
  const kind = surface?.kind || "unknown";
  if (kind === "launcher") {
    const sling = surface.mat !== "cannon";
    const body = sling
      ? `<path d="M10 29v-9M10 20L5 9M10 20l5-11" fill="none" stroke="${hex(MATERIALS.timber.base)}" stroke-width="3.4" stroke-linecap="round"/><path d="M5 9q5 6 10 0" fill="none" stroke="#dc2626" stroke-width="2"/>`
      : `<g transform="rotate(-28 11 20)"><rect x="3" y="15" width="17" height="9" rx="2.5" fill="${hex(MATERIALS.enamel.base)}" stroke="${INK}" stroke-width="1.6"/></g><circle cx="8" cy="26" r="3.6" fill="#8d99a6" stroke="${INK}" stroke-width="1.4"/>`;
    // The push: an arrow out of the launcher
    return sv(`${body}<path d="M16 17l11-9" stroke="${UI.hurt}" stroke-width="2.6" stroke-linecap="round"/><path d="M21.5 7.2l6.3.4-.9 6.2" fill="none" stroke="${UI.hurt}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>`);
  }
  if (kind === "stretch" || kind === "unknown") {
    // A limb pulled long, with an arrow at each end
    return sv(
      `<path d="M9 16h14" stroke="${INK}" stroke-width="7" stroke-linecap="round"/><path d="M9 16h14" stroke="${BAND_COL.near}" stroke-width="4.4" stroke-linecap="round"/>` +
        `<path d="M6 11l-4 5 4 5M26 11l4 5-4 5" fill="none" stroke="${INK}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>`
    );
  }
  // The surface's normal (into Boop). With none, the floor's.
  let nx = Array.isArray(n) ? Number(n[0]) || 0 : 0;
  let ny = Array.isArray(n) ? Number(n[1]) || 0 : 1;
  const L = Math.hypot(nx, ny);
  if (L < 1e-3) {
    nx = 0;
    ny = 1;
  } else {
    nx /= L;
    ny /= L;
  }
  if (kind === "floor") {
    nx = 0;
    ny = 1;
  } else if (kind === "ceiling") {
    nx = 0;
    ny = -1;
  }
  // The slab lies behind its face (against n), and his way in comes from the side that n points to.
  // SVG's y points down: n on the screen is (nx, -ny). The picture's middle is at (16, 16).
  const fx = 16 - 2 * nx;
  const fy = 16 + 2 * ny;
  const ang = (Math.atan2(nx, ny) * 180) / Math.PI; // turns the slab's back (local +y) to -n on the screen
  const m = matFill(surface.mat);
  const T = 9;
  const Ls = 28;
  const slab =
    `<g transform="translate(${f1(fx)} ${f1(fy)}) rotate(${f1(ang)})">` +
    `<rect x="${-Ls / 2}" y="0" width="${Ls}" height="${T}" rx="1.6" fill="${m.base}" stroke="${INK}" stroke-width="1.6"/>` +
    `<g>${matMarks(surface.mat, Ls, T)}</g>` +
    `</g>`;
  // His way in: an arrow to the face, along -n
  const ax = fx + nx * 12;
  const ay = fy - ny * 12;
  const bx = fx + nx * 2.6;
  const by = fy - ny * 2.6;
  const hx = -nx;
  const hy = ny;
  const lx = bx - hx * 4.5 + -hy * 3.6;
  const ly = by - hy * 4.5 + hx * 3.6;
  const rx = bx - hx * 4.5 - -hy * 3.6;
  const ry = by - hy * 4.5 - hx * 3.6;
  const arrow =
    `<path d="M${f1(ax)} ${f1(ay)}L${f1(bx)} ${f1(by)}" stroke="${UI.hurt}" stroke-width="2.6" stroke-linecap="round"/>` +
    `<path d="M${f1(lx)} ${f1(ly)}L${f1(bx)} ${f1(by)}L${f1(rx)} ${f1(ry)}" fill="none" stroke="${UI.hurt}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>`;
  return sv(slab + arrow);
}

// ---------------------------------------------------------------------------
// The strip: the course from the side
// ---------------------------------------------------------------------------

/** The pose that he held at a hit in flight, as a fact (the poses' names in the play). */
const POSE_WORDS = Object.freeze({ curl: "in Curl", brace: "in Brace", spread: "in Spread" });

/**
 * The strip as an SVG string, at most ``w`` px wide and STRIP_H_MAX px tall, drawn at its own pixel
 * size (its words keep their size). It shows the course up to a little over his path's top.
 */
const STRIP_H_MAX = 92;
export function stripSvg(strip, w = 364) {
  if (!strip) return "";
  const [sw, sh] = strip.size;
  const xs = [-1.2, sw + 0.4];
  for (const p of strip.path) xs.push(p[0]);
  const x0 = Math.min(...xs) - 0.3;
  const x1 = Math.max(...xs) + 0.3;
  const yTop = Math.min(sh, Math.max(2.4, ...strip.path.map((p) => p[1] + 0.7), ...strip.marks.map((m) => m.at[1] + 0.7)));
  const k = Math.min((w - 8) / (x1 - x0), (STRIP_H_MAX - 16) / yTop);
  const H = Math.round(yTop * k + 16);
  const W = Math.round((x1 - x0) * k + 8);
  const X = (x) => 4 + (x - x0) * k;
  const Y = (y) => H - 9 - y * k;
  const out = [];
  // The floor
  out.push(`<rect x="0" y="${f1(Y(0))}" width="${W}" height="9" fill="${INK}" fill-opacity="0.12"/>`);
  out.push(`<path d="M0 ${f1(Y(0))}H${W}" stroke="${INK}" stroke-opacity="0.55" stroke-width="1.4"/>`);
  // The toys on the course
  for (const t of strip.toys || []) {
    if (t.toy === "mattress") out.push(`<rect x="${f1(X(t.x - 1.2))}" y="${f1(Y(0.48))}" width="${f1(2.4 * k)}" height="${f1(0.48 * k)}" rx="2" fill="${hex(MATERIALS.foam.base)}" stroke="${INK}" stroke-width="1"/>`);
    else if (t.toy === "pad") out.push(`<path d="M${f1(X(t.x - 0.6))} ${f1(Y(0.62))}L${f1(X(t.x + 0.6))} ${f1(Y(0.04))}H${f1(X(t.x - 0.6))}Z" fill="${hex(MATERIALS.pad.base)}" stroke="${INK}" stroke-width="1"/>`);
    else if (t.toy === "spring") out.push(`<rect x="${f1(X(t.x - 0.45))}" y="${f1(Y(0.32))}" width="${f1(0.9 * k)}" height="${f1(0.32 * k)}" fill="${hex(MATERIALS.steel.base)}" stroke="${INK}" stroke-width="1"/>`);
    else if (t.toy === "fan") out.push(`<rect x="${f1(X(t.x - 1.4))}" y="${f1(Y(Math.min(yTop, 7)))}" width="${f1(2.8 * k)}" height="${f1(Math.min(yTop, 7) * k)}" fill="${UI.lift}" fill-opacity="0.16"/>`);
  }
  // The stage's pieces: walls in their material, goals in the goal's paint
  for (const p of strip.pieces) {
    const [ax, ay, bx, by, r] = p.seg;
    const wpx = Math.max(2.2, 2 * r * k);
    let col = matFill(p.mat || "concrete").base;
    if (p.goal) col = p.kind === "target" ? UI.goalMark : UI.goalWall;
    const dash = p.goal && p.met ? ` stroke-dasharray="${f1(wpx)} ${f1(wpx)}" stroke-opacity="0.6"` : "";
    out.push(`<path d="M${f1(X(ax))} ${f1(Y(ay))}L${f1(X(bx))} ${f1(Y(by))}" stroke="${INK}" stroke-width="${f1(wpx + 1.6)}" stroke-linecap="round"${dash}/>`);
    out.push(`<path d="M${f1(X(ax))} ${f1(Y(ay))}L${f1(X(bx))} ${f1(Y(by))}" stroke="${col}" stroke-width="${f1(wpx)}" stroke-linecap="round"${dash}/>`);
  }
  // The launcher
  const lx = X(strip.launch[0]);
  const ly = Y(strip.launch[1]);
  out.push(`<path d="M${f1(lx)} ${f1(ly)}v-9M${f1(lx)} ${f1(ly - 9)}l-4-6M${f1(lx)} ${f1(ly - 9)}l4-6" stroke="${hex(MATERIALS.timber.base)}" stroke-width="2.2" stroke-linecap="round"/>`);
  // His path
  for (const p of strip.path) out.push(`<circle cx="${f1(X(p[0]))}" cy="${f1(Y(p[1]))}" r="1.5" fill="${INK}" fill-opacity="0.5"/>`);
  // The miss: the gap, or where he went past the goal
  const miss = strip.miss;
  if (miss?.kind) {
    const gp = strip.pieces.find((p) => p.key === miss.goal);
    const label = missLabel(miss);
    if (gp && label) {
      const [ax, ay, bx, by, r] = gp.seg;
      const gx = Math.min(ax, bx) - r;
      const gTop = Math.max(ay, by);
      let tx = X(gx);
      let ty = Y(gTop) - 6;
      if (miss.kind === "short" && Number.isFinite(strip.front) && miss.gapM >= 0.05) {
        const fx = X(strip.front);
        const yb = Y(0) - 5;
        out.push(`<path d="M${f1(fx)} ${f1(yb - 4)}v8M${f1(X(gx))} ${f1(yb - 4)}v8M${f1(fx)} ${f1(yb)}H${f1(X(gx))}" stroke="${UI.hurt}" stroke-width="1.8" stroke-linecap="round"/>`);
        tx = 0.5 * (fx + X(gx));
        ty = yb - 7;
      }
      ty = Math.max(15, ty);
      const tw = 6.2 * label.length + 10;
      const bx0 = Math.max(2, Math.min(W - tw - 2, tx - tw / 2));
      out.push(`<rect x="${f1(bx0)}" y="${f1(ty - 12)}" width="${f1(tw)}" height="15" rx="7" fill="${INK}"/>`);
      out.push(`<text x="${f1(bx0 + tw / 2)}" y="${f1(ty - 1.6)}" text-anchor="middle" font-size="10.5" font-weight="800" fill="#fff4dc" font-family="ui-rounded,'Segoe UI',system-ui,sans-serif">${label}</text>`);
    }
  }
  // Where he stopped
  if (strip.stop) {
    const sx = X(strip.stop[0]);
    const sy = Y(Math.max(0.15, strip.stop[1]));
    out.push(`<circle cx="${f1(sx)}" cy="${f1(sy)}" r="5" fill="#ff8a66" stroke="${INK}" stroke-width="1.6"/>`);
  }
  // A numbered mark at each hurt; marks at one place stand side by side
  const placed = [];
  for (const m of strip.marks) {
    let mx = X(m.at[0]);
    const my = Math.max(8, Y(m.at[1]));
    while (placed.some(([px, py]) => Math.abs(px - mx) < 13 && Math.abs(py - my) < 13)) mx += 15;
    placed.push([mx, my]);
    out.push(`<circle cx="${f1(mx)}" cy="${f1(my)}" r="7" fill="${BAND_COL[m.band] || INK}" stroke="${INK}" stroke-width="1.8"/>`);
    out.push(`<text x="${f1(mx)}" y="${f1(my + 3.5)}" text-anchor="middle" font-size="10" font-weight="800" fill="${isHurtBand(m.band) ? "#fff" : INK}" font-family="ui-rounded,'Segoe UI',system-ui,sans-serif">${m.n}</text>`);
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true">${out.join("")}</svg>`;
}

// ---------------------------------------------------------------------------
// The panel
// ---------------------------------------------------------------------------

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** The card's read-out. ``el``: its element; ``render(model)`` draws it (hidden when the model's mode is ""). */
export function createHurtReadout() {
  addCss();
  const root = el("div", "hr");
  root.id = "range-card-readout";
  root.hidden = true;
  const top = el("div", "hr-top");
  const fig = el("div", "hr-fig");
  const rows = el("div", "hr-rows");
  top.append(fig, rows);
  const missRow = el("div", "hr-miss");
  const strip = el("div", "hr-strip");
  const meterBox = el("div", "hr-meters");
  root.append(top, missRow, strip, meterBox);
  let key = "";
  let last = null;

  function render(model) {
    last = model;
    const k = JSON.stringify(model);
    if (k === key) return;
    key = k;
    root.hidden = !model || (!model.mode && !model.meters);
    if (root.hidden) return;
    // The figure and its key
    fig.textContent = "";
    fig.hidden = !model.figure;
    top.hidden = !model.figure && !model.rows.length;
    if (model.figure) {
      const pic = el("div", "hr-pic");
      pic.innerHTML = figureSvg(model.figure);
      const keyEl = el("div", "hr-key");
      for (const b of KEY_BANDS) {
        const s = el("span");
        const sw = el("i");
        sw.style.background = BAND_COL[b];
        s.append(sw, KEY_WORDS[b]);
        keyEl.appendChild(s);
      }
      fig.append(pic, keyEl);
    }
    // The rows
    rows.textContent = "";
    model.rows.forEach((r, i) => {
      const row = el("div", `hr-row${i === 0 ? " first" : ""}`);
      row.dataset.band = r.band;
      row.dataset.parts = r.parts.join(",");
      const num = el("div", "hr-num", String(i + 1));
      const main = el("div", "hr-main");
      const what = el("div", "hr-what");
      const st = el("span", "hr-state", BAND_WORDS[r.band] || r.band);
      st.style.background = BAND_COL[r.band];
      what.append(el("b", "", r.word), st);
      const by = el("div", "hr-by");
      const pic = el("span");
      pic.innerHTML = surfaceSvg(r.surface, r.n);
      const word = el("span", "hr-word", `${r.surface.word} `);
      if (r.speed > 0) word.append(el("span", "hr-speed", `${r.speed} m/s`));
      const pose = r.when === "flight" ? POSE_WORDS[r.pose] : "";
      if (pose) word.append(" ", el("span", "hr-pose", pose));
      by.append(pic.firstChild || pic, word);
      const load = el("div", "hr-load");
      const bar = el("span", "hr-bar");
      const fill = el("i");
      fill.style.width = `${(100 * r.bar.fill).toFixed(1)}%`;
      fill.style.background = r.bar.over ? UI.hurt : BAND_COL[r.band];
      const tick = el("em");
      tick.style.left = `${(100 * r.bar.limit).toFixed(1)}%`;
      bar.append(fill, tick);
      if (i === 0) {
        const cap = el("small", "", "limit");
        cap.style.left = `${(100 * r.bar.limit).toFixed(1)}%`;
        bar.append(cap);
      }
      load.append(bar, el("b", "", r.pct));
      const cov = el("div", "hr-cover");
      const art = el("span");
      if (r.cover.row) {
        art.innerHTML = itemArt(r.cover.row, r.cover.tier);
        cov.append(art.firstChild || art);
      }
      cov.append(r.cover.tier > 0 ? `${r.cover.word} on` : r.cover.word);
      main.append(what, by, load, cov);
      row.append(num, main);
      rows.appendChild(row);
    });
    rows.hidden = !model.rows.length;
    // A miss: what happened, as a fact, and its bar on one scale
    missRow.textContent = "";
    missRow.hidden = !model.miss;
    if (model.miss) {
      const mi = model.miss;
      const ic = el("span", "hr-miss-ic");
      ic.innerHTML = goalIcon(mi.goal);
      const main = el("div", "hr-miss-main");
      main.append(el("b", "", mi.line));
      if (mi.bar) {
        const bar = el("div", "hr-mbar");
        bar.dataset.unit = mi.bar.unit;
        const fill = el("i");
        fill.style.width = `${(100 * Math.max(0, Math.min(1, mi.bar.fill))).toFixed(1)}%`;
        const mark = el("em");
        mark.style.left = `${(100 * Math.max(0, Math.min(1, mi.bar.mark))).toFixed(1)}%`;
        bar.append(fill, mark);
        const txt = el("div", "hr-mtext");
        txt.append(el("span", "", mi.bar.value), el("span", "", mi.bar.need));
        main.append(bar, txt);
      }
      missRow.append(ic, main);
      missRow.dataset.kind = mi.kind;
    }
    // The strip
    strip.innerHTML = model.strip ? stripSvg(model.strip, model.wide ? 364 : 304) : "";
    strip.hidden = !model.strip;
    // The run's top speed and the hit that decided it, on the band's scale and marks (range_meters.js)
    meterBox.textContent = "";
    // A run that ended whole has no red bar (range_meters.js): only a hurt run's hit is red
    const mb = model.meters ? cardMeters(document, model.meters, model.launcherTop || 0, model.wide ? 244 : 184, model.mode !== "hurt") : null;
    if (mb) meterBox.appendChild(mb);
    meterBox.hidden = !mb;
  }

  /** What the panel shows now (the proofs and the page's state read it). */
  function state() {
    if (!last || root.hidden) return null;
    return {
      mode: last.mode,
      meters: !meterBox.hidden,
      figure: last.figure ? Object.fromEntries(Object.entries(last.figure.parts).map(([p, v]) => [p, v.band])) : null,
      rows: [...rows.querySelectorAll(".hr-row")].map((d) => ({ parts: d.dataset.parts, band: d.dataset.band, text: d.textContent })),
      strip: Boolean(last.strip),
      miss: last.strip?.miss?.kind || last.miss?.kind || "",
      missLine: last.miss ? last.miss.line : "",
      missBar: last.miss?.bar ? { ...last.miss.bar } : null,
    };
  }

  return { el: root, render, state };
}
