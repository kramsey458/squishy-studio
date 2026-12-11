/**
 * The aim gauge (docs/RANGE.md section 8), 2026-12-08. The owner: "add a UI mechanic to indicate the
 * relative angle and power generated for the launch device so its visual".
 *
 * While the player pulls, two marks stand at the launcher, the same size on the page at every zoom:
 * - the dial: an arc from flat to straight up (and under flat for the cannon) with a tick each
 *   GAUGE.tickDeg, the launcher's own aim range solid, and a needle at the aim's angle;
 * - the power meter: a bar behind Boop (over the hand's path) that fills with the pull from empty to
 *   full. The share under the least pull that fires is shaded; the top (a full pull: the launcher's
 *   own limit) has a cap. The fill warms over its last part, as the cannon's coil and the sling's
 *   bands do.
 * - the hurt zone on the meter (2026-12-08): the part of the pull where the launch itself hurts Boop
 *   with the gear that he wears now. A red hatched collar stands on that part of the meter, and an
 *   amber collar on the part before it, where a part of him passes 75 % of its limit. The fill
 *   takes the zone's colour when the pull is in it. The server gives the zone (kit.launch_zone,
 *   server/range_launch.py: the launch load of the real sim against the sim's own limits). Body gear
 *   moves the zone up, and a stronger launcher moves it down. A launcher with no zone has the cap.
 * The last shot's angle and pull stay as a ghost mark on both (in its result's colour), so the
 * player can repeat or adjust a shot. No numbers in the play space: the top bar shows them, small.
 * The needle is dark on a light rim: it reads over the aim's white arrow, which runs along it. When
 * the player pans the launcher off the page during the aim, the gauge stays at the page's edge.
 * The gauge reads the aim that the arrow draws and the server launches (the same angle and pull):
 * it computes no second truth.
 *
 * gaugeGeom is plain geometry (node tests: tests/e2e/test_range_logic.mjs); createAimGauge draws it.
 */

export const GAUGE = Object.freeze({
  rPageFrac: 0.11, // the dial's radius: this share of the page's 16:9 height (119 px at 1080)
  rMinPx: 84,
  rMaxPx: 132,
  topDeg: 90, // the dial's arc ends straight up
  tickDeg: 15,
  majorDeg: Object.freeze([0, 45, 90]),
  needleIn: 0.72, // the needle from and to these shares of the radius (Boop's body stays clear)
  needleOut: 1.2,
  ghostIn: 1.04, // the ghost's mark on the dial: a notch outside the arc, its tip in
  ghostOut: 1.28,
  ghostHalfPx: 7,
  meterX: -1.1, // the meter's centre line in radii from the dial's centre: behind Boop, over the hand's path
  meterTop: -1.12, // the meter's ends in radii (the page's y down)
  meterBottom: 0.08,
  meterWPx: 16,
  collarPx: 7, // the hurt zone's collar stands this far out of the meter on each side
  riskCollarPx: 4, // the risk part's collar: narrower, so the hurt zone reads first
  fullFrom: 0.94, // the top share of the meter: the launcher's limit (a full pull)
  warmFrom: 0.8, // with no zone from the server: the fill warms from this pull
  edgePx: 46, // the gauge stays this far inside the page's sides (clear of the edge tabs) and 12 px from its top and bottom
  // its extent in radii round the dial's centre: the meter's left side (with the ghost's notch), the
  // arc's right end, its top and its lowest point (the cannon's -30 deg)
  extent: Object.freeze({ left: 1.1, right: 1.3, up: 1.3, down: 0.66 }),
});

import { UI } from "./range_look/ui_css.js";

// The family's ink and chalk (client/src/range_look/ui_css.js): a dark edge under a light face reads
// on a light sky, on dark trees and on the sunset alike
const INK = UI.ink; // the arrow's rim (range_look/marks.js)
const FACE = UI.chalk;
const WARM = [246, 150, 46]; // a full pull's warm colour, and the risk part of the zone
const COOL = [255, 244, 220]; // the fill under it: chalk
const HURT = [207, 74, 47]; // the hurt zone: UI.hurt
const rgb = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;

const clamp01 = (v) => Math.min(1, Math.max(0, Number(v) || 0));

/** The dial's radius in CSS px on a page ``pageW`` x ``pageH``: page pixels, the same at every zoom. */
export function gaugeRadius(pageW, pageH) {
  const W = Number(pageW) || 0;
  const H = Number(pageH) || 0;
  const r = GAUGE.rPageFrac * Math.min(H, (9 / 16) * W);
  return Math.min(GAUGE.rMaxPx, Math.max(GAUGE.rMinPx, r));
}

/** A point at ``r`` px from (cx, cy) at ``deg`` (0: forward, 90: up; the page's y down). */
export function dialPoint(cx, cy, r, deg) {
  const a = (Number(deg) * Math.PI) / 180;
  return [cx + r * Math.cos(a), cy - r * Math.sin(a)];
}

/**
 * The zone of a launcher at an aim angle: {risk, hurt} as shares of a full pull, or null (the server
 * gave none). ``zone``: SCENE.range.kit.launch_zone[launcher] = {risk, hurt, angles: [[deg, risk,
 * hurt], ...]}. Between two measured angles: a straight line (server/range_launch.py does the same).
 * ``hurt`` of 1: no pull of this launcher hurts him at the launch.
 */
export function zoneAt(zone, angleDeg) {
  if (!zone || typeof zone !== "object") return null;
  let risk = Number(zone.risk);
  let hurt = Number(zone.hurt);
  const rows = Array.isArray(zone.angles) ? zone.angles.filter((r) => Array.isArray(r) && r.length >= 3 && r.every((v) => Number.isFinite(Number(v)))) : [];
  if (rows.length) {
    const a = Number(angleDeg) || 0;
    const at = rows.map((r) => r.map(Number)).sort((u, v) => u[0] - v[0]);
    let k = at.findIndex((r) => a <= r[0]);
    if (k === 0) [, risk, hurt] = at[0];
    else if (k < 0) [, risk, hurt] = at[at.length - 1];
    else {
      const [a0, r0, h0] = at[k - 1];
      const [a1, r1, h1] = at[k];
      const t = (a - a0) / Math.max(1e-9, a1 - a0);
      risk = r0 + (r1 - r0) * t;
      hurt = h0 + (h1 - h0) * t;
    }
  }
  if (!Number.isFinite(hurt)) return null;
  hurt = clamp01(hurt);
  return { risk: Number.isFinite(risk) ? Math.min(clamp01(risk), hurt) : hurt, hurt };
}

/**
 * How near a pull is to the launch that hurts him: {level, state}, or null with no zone.
 * "safe" (level 0): under the risk part. "risk": level from 0 at its start to 1 at the hurt zone.
 * "hurt" (level 1): the launch itself hurts him. Boop's face and the launcher's strain read the
 * level (range_view.js), so the gauge, his face and the launcher say one thing.
 */
export function dangerAt(zone, angleDeg, pull) {
  const z = zoneAt(zone, angleDeg);
  if (!z) return null;
  const p = clamp01(pull);
  if (z.hurt < 1 && p >= z.hurt) return { level: 1, state: "hurt" };
  if (p < z.risk) return { level: 0, state: "safe" };
  return { level: clamp01((p - z.risk) / Math.max(1e-6, z.hurt - z.risk)), state: "risk" };
}

/**
 * The last shot on the scale of the launcher now: the pull that gives the same launch speed. A
 * stronger launcher moves the mark down, so the pull that worked stays in view (the speed is what
 * his body and the goal feel). ``ghost``: {pull, speed}. ``power``: the launcher's top speed (m/s).
 */
export function ghostPull(ghost, power) {
  const v = Number(ghost?.speed);
  const top = Number(power);
  if (!(v > 0) || !(top > 0)) return clamp01(ghost?.pull);
  return clamp01(v / top);
}

/**
 * The gauge's geometry in CSS px. ``g``: {cx, cy} the dial's centre (Boop's seat at rest), the page's
 * size, ``range`` [lo, hi] the launcher's aim range (deg), the aim's ``angleDeg`` and ``pull`` (0..1),
 * ``pullMin`` (a shorter pull does not fire), ``ghost`` {angleDeg, pull, colour} or null, ``zone``
 * the launcher's hurt zone (zoneAt) or null.
 */
export function gaugeGeom(g) {
  const R = gaugeRadius(g.pageW, g.pageH);
  // The dial's centre, kept in the page (under ``topPx``, the page's top band): a launcher panned off
  // the page leaves the gauge at its edge
  const E = GAUGE.extent;
  const W = Number(g.pageW) || 0;
  const H = Number(g.pageH) || 0;
  const meterLeft = E.left * R + GAUGE.meterWPx / 2 + GAUGE.collarPx + 2 * GAUGE.ghostHalfPx + 6;
  const x0 = GAUGE.edgePx + meterLeft;
  const x1 = W - GAUGE.edgePx - E.right * R;
  const y0 = (Number(g.topPx) || 0) + 12 + E.up * R;
  const y1 = H - 12 - E.down * R;
  const rx = Number(g.cx) || 0;
  const ry = Number(g.cy) || 0;
  const cx = x1 > x0 ? Math.min(x1, Math.max(x0, rx)) : rx;
  const cy = y1 > y0 ? Math.min(y1, Math.max(y0, ry)) : ry;
  const pinned = Math.abs(cx - rx) > 0.5 || Math.abs(cy - ry) > 0.5;
  const rng = Array.isArray(g.range) && g.range.length === 2 ? g.range.map(Number) : [0, GAUGE.topDeg];
  const lo = Math.min(0, rng[0]);
  const own = [Math.max(lo, rng[0]), Math.min(GAUGE.topDeg, rng[1])];
  const ticks = [];
  for (let d = Math.ceil(lo / GAUGE.tickDeg - 1e-9) * GAUGE.tickDeg; d <= GAUGE.topDeg + 1e-9; d += GAUGE.tickDeg) {
    ticks.push({ deg: d, major: GAUGE.majorDeg.includes(d), own: d >= own[0] - 1e-6 && d <= own[1] + 1e-6 });
  }
  const angleDeg = Number(g.angleDeg) || 0;
  const pull = clamp01(g.pull);
  const pullMin = clamp01(g.pullMin);
  const mx = cx + GAUGE.meterX * R;
  const yTop = cy + GAUGE.meterTop * R;
  const yBot = cy + GAUGE.meterBottom * R;
  const yAt = (p) => yBot + (yTop - yBot) * clamp01(p);
  const gh = g.ghost && Number.isFinite(Number(g.ghost.angleDeg)) && Number.isFinite(Number(g.ghost.pull)) ? g.ghost : null;
  const z = zoneAt(g.zone, angleDeg);
  const danger = dangerAt(g.zone, angleDeg, pull);
  return {
    R,
    cx,
    cy,
    pinned,
    lo,
    hi: GAUGE.topDeg,
    own,
    ticks,
    angleDeg,
    needle: [dialPoint(cx, cy, GAUGE.needleIn * R, angleDeg), dialPoint(cx, cy, GAUGE.needleOut * R, angleDeg)],
    pull,
    pullMin,
    ok: pull >= pullMin,
    meter: {
      x: mx,
      w: GAUGE.meterWPx,
      yTop,
      yBot,
      fillY: yAt(pull),
      minY: yAt(pullMin),
      fullY: yAt(GAUGE.fullFrom),
      // The zone on the meter: the risk part from riskY up to hurtY, the hurt zone from hurtY to the top
      riskY: z && z.risk < 1 ? yAt(z.risk) : null,
      hurtY: z && z.hurt < 1 ? yAt(z.hurt) : null,
    },
    // {risk, hurt, whole: no pull hurts him at the launch, state and level of the pull now}, or null
    zone: z ? { risk: z.risk, hurt: z.hurt, whole: z.hurt >= 1, state: danger.state, level: danger.level } : null,
    ghost: gh
      ? {
          angleDeg: Number(gh.angleDeg),
          pull: clamp01(gh.pull),
          colour: gh.colour || "#8b93a1",
          mark: [dialPoint(cx, cy, GAUGE.ghostIn * R, Number(gh.angleDeg)), dialPoint(cx, cy, GAUGE.ghostOut * R, Number(gh.angleDeg))],
          notch: ghostNotch(cx, cy, R, Number(gh.angleDeg)),
          y: yAt(gh.pull),
        }
      : null,
  };
}

/** The ghost's notch on the dial: a triangle outside the arc, its tip in at GAUGE.ghostIn (CSS px points). */
export function ghostNotch(cx, cy, R, deg) {
  const tip = dialPoint(cx, cy, GAUGE.ghostIn * R, deg);
  const [bx, by] = dialPoint(cx, cy, GAUGE.ghostOut * R, deg);
  const a = (Number(deg) * Math.PI) / 180;
  const nx = Math.sin(a) * GAUGE.ghostHalfPx; // across the ray (the page's y down)
  const ny = Math.cos(a) * GAUGE.ghostHalfPx;
  return [tip, [bx + nx, by + ny], [bx - nx, by - ny]];
}

/**
 * The fill's colour at ``pull``. With a zone (``danger`` of dangerAt): chalk under it, warming over
 * the risk part, red in the hurt zone. With none: chalk, warming over the last part (GAUGE.warmFrom
 * to a full pull).
 */
export function fillColour(pull, danger = null) {
  if (danger && danger.state === "hurt") return rgb(HURT);
  const t = danger ? clamp01(danger.level) : clamp01((clamp01(pull) - GAUGE.warmFrom) / (1 - GAUGE.warmFrom));
  return rgb(COOL.map((v, i) => Math.round(v + (WARM[i] - v) * t)));
}

/** The numbers for the top bar: the angle (deg) and the pull (percent of a full pull). */
export function aimNumbers(angleDeg, pull) {
  return { deg: Math.round(Number(angleDeg) || 0), pct: Math.round(100 * clamp01(pull)) };
}

const SVGNS = "http://www.w3.org/2000/svg";

const GAUGE_CSS = `
.rg-gauge{position:fixed;left:0;top:0;width:100vw;height:100vh;z-index:6;pointer-events:none;opacity:0;transition:opacity .12s ease;overflow:visible}
.rg-gauge.on{opacity:1}
.rg-aimread{pointer-events:none;display:flex;align-items:center;gap:10px;flex-shrink:0;height:32px;box-sizing:border-box;padding:0 12px;border-radius:10px;background:var(--rg-ink2);
  color:var(--rg-chalk);font:800 14px/1.2 var(--rg-font);font-variant-numeric:tabular-nums;white-space:nowrap}
.rg-aimread[hidden]{display:none}
.rg-aimread small{font:600 12px/1.2 var(--rg-font);color:var(--rg-mute);display:flex;align-items:center;gap:5px}
.rg-aimread small[hidden]{display:none}
.rg-aimread i{display:inline-block;width:8px;height:8px;border-radius:50%;border:1px solid var(--rg-chalk)}
`;

function svgEl(doc, tag, attrs = {}) {
  const e = doc.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  return e;
}

function arcPath(cx, cy, r, a0, a1) {
  const [x0, y0] = dialPoint(cx, cy, r, a0);
  const [x1, y1] = dialPoint(cx, cy, r, a1);
  const large = a1 - a0 > 180 ? 1 : 0;
  return `M${x0.toFixed(1)},${y0.toFixed(1)} A${r.toFixed(1)},${r.toFixed(1)} 0 ${large} 0 ${x1.toFixed(1)},${y1.toFixed(1)}`;
}

const line = (e, [[x0, y0], [x1, y1]]) => {
  e.setAttribute("x1", x0.toFixed(1));
  e.setAttribute("y1", y0.toFixed(1));
  e.setAttribute("x2", x1.toFixed(1));
  e.setAttribute("y2", y1.toFixed(1));
};

/**
 * The gauge on the page: an SVG over the play (no pointer events) and ``readout``, a small box for
 * the top bar. ``update(g)``: g as gaugeGeom's input, or null (hidden). ``last``: the geometry shown
 * (for the proofs), or null.
 */
export function createAimGauge(doc) {
  const style = doc.createElement("style");
  style.textContent = GAUGE_CSS;
  doc.head.appendChild(style);
  const root = svgEl(doc, "svg", { class: "rg-gauge", id: "range-gauge", "aria-hidden": "true" });
  const round = { "stroke-linecap": "round", fill: "none" };
  // Each mark: a dark rim under a light face (as the aim's arrow)
  const pair = (tag, rimAttrs, faceAttrs, rim = INK, face = FACE) => {
    const a = svgEl(doc, tag, { ...round, stroke: rim, ...rimAttrs });
    const b = svgEl(doc, tag, { ...round, stroke: face, ...faceAttrs });
    return [a, b];
  };
  const arcAll = pair("path", { "stroke-width": 6, "stroke-opacity": 0.3 }, { "stroke-width": 3, "stroke-opacity": 0.6 });
  const arcOwn = pair("path", { "stroke-width": 8.5, "stroke-opacity": 0.9 }, { "stroke-width": 4.5 });
  const nTicks = Math.floor((GAUGE.topDeg + 90) / GAUGE.tickDeg) + 1;
  const ticks = Array.from({ length: nTicks }, () => pair("line", { "stroke-width": 6, "stroke-opacity": 0.9 }, { "stroke-width": 3 }));
  // The needle: dark on a light rim (the aim's white arrow runs along it)
  const needle = pair("line", { "stroke-width": 10 }, { "stroke-width": 5 }, FACE, INK);
  const knob = svgEl(doc, "circle", { r: 6, fill: INK, stroke: FACE, "stroke-width": 2.5 });
  const notch = svgEl(doc, "polygon", { stroke: INK, "stroke-width": 2.2, "stroke-linejoin": "round" });
  // The meter: a dark track, a light fill that warms at the top, the weak share and the top's cap
  const track = svgEl(doc, "rect", { rx: GAUGE.meterWPx / 2, fill: INK, "fill-opacity": 0.72, stroke: FACE, "stroke-width": 2.5 });
  // The zone: a collar round the meter (amber: near his limit, red with a hatch: the launch hurts
  // him) and the same colour in the track. The hatch tells the two apart with no colour
  const defs = svgEl(doc, "defs");
  const hatch = svgEl(doc, "pattern", { id: "rg-gauge-hatch", width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
  hatch.append(svgEl(doc, "rect", { width: 6, height: 6, fill: rgb(HURT) }), svgEl(doc, "rect", { width: 2.2, height: 6, fill: INK, "fill-opacity": 0.55 }));
  defs.append(hatch);
  const collar = (fillAttr) => svgEl(doc, "rect", { rx: 4, fill: fillAttr, stroke: INK, "stroke-width": 2, "stroke-linejoin": "round" });
  const riskCollar = collar(rgb(WARM));
  const hurtCollar = collar("url(#rg-gauge-hatch)");
  const riskIn = svgEl(doc, "rect", { fill: rgb(WARM), "fill-opacity": 0.4 });
  const hurtIn = svgEl(doc, "rect", { fill: rgb(HURT), "fill-opacity": 0.5 });
  const hurtEdge = pair("line", { "stroke-width": 7 }, { "stroke-width": 3 }, INK, FACE);
  const weak = svgEl(doc, "rect", { fill: FACE, "fill-opacity": 0.22 });
  const fill = svgEl(doc, "rect", { rx: 2 });
  const full = pair("line", { "stroke-width": 7 }, { "stroke-width": 3 }, FACE, INK);
  const ghostBar = svgEl(doc, "line", { "stroke-width": 3, "stroke-linecap": "round" });
  const ghostTri = svgEl(doc, "polygon", { stroke: INK, "stroke-width": 2.2, "stroke-linejoin": "round" });
  const g0 = svgEl(doc, "g");
  g0.append(arcAll[0], arcAll[1], arcOwn[0], arcOwn[1]);
  for (const t of ticks) g0.append(t[0], t[1]);
  g0.append(notch, needle[0], needle[1], knob, riskCollar, hurtCollar, track, riskIn, hurtIn, weak, fill, full[0], full[1]);
  g0.append(hurtEdge[0], hurtEdge[1], ghostBar, ghostTri);
  root.append(defs, g0);

  const readout = doc.createElement("div");
  readout.className = "rg-aimread";
  readout.id = "range-aim-read";
  readout.hidden = true;
  const readNow = doc.createElement("span");
  const readLast = doc.createElement("small");
  const readDot = doc.createElement("i");
  const readLastText = doc.createElement("span");
  readLast.append(readDot, readLastText);
  readout.append(readNow, readLast);

  let last = null;
  let lastText = "";
  return {
    el: root,
    readout,
    get last() {
      return last;
    },
    update(input) {
      if (!input) {
        if (last) {
          root.classList.remove("on");
          readout.hidden = true;
          last = null;
        }
        return;
      }
      const G = gaugeGeom(input);
      last = G;
      root.classList.add("on");
      const { R, cx, cy } = G;
      for (const e of arcAll) e.setAttribute("d", arcPath(cx, cy, R, G.lo, G.hi));
      for (const e of arcOwn) e.setAttribute("d", arcPath(cx, cy, R, G.own[0], G.own[1]));
      ticks.forEach((t, i) => {
        const k = G.ticks[i];
        for (const e of t) e.style.display = k ? "" : "none";
        if (!k) return;
        const [a, b] = k.major ? [0.82, 1.06] : [0.9, 1.0];
        for (const e of t) line(e, [dialPoint(cx, cy, a * R, k.deg), dialPoint(cx, cy, b * R, k.deg)]);
        t[0].setAttribute("stroke-opacity", k.own ? 0.85 : 0.3);
        t[1].setAttribute("stroke-opacity", k.own ? 1 : 0.55);
      });
      for (const e of needle) line(e, G.needle);
      knob.setAttribute("cx", G.needle[1][0].toFixed(1));
      knob.setAttribute("cy", G.needle[1][1].toFixed(1));
      const m = G.meter;
      const x0 = m.x - m.w / 2;
      track.setAttribute("x", x0.toFixed(1));
      track.setAttribute("y", m.yTop.toFixed(1));
      track.setAttribute("width", m.w);
      track.setAttribute("height", (m.yBot - m.yTop).toFixed(1));
      weak.setAttribute("x", (x0 + 2).toFixed(1));
      weak.setAttribute("y", m.minY.toFixed(1));
      weak.setAttribute("width", m.w - 4);
      weak.setAttribute("height", Math.max(0, m.yBot - m.minY - 2).toFixed(1));
      fill.setAttribute("x", (x0 + 2).toFixed(1));
      fill.setAttribute("y", m.fillY.toFixed(1));
      fill.setAttribute("width", m.w - 4);
      fill.setAttribute("height", Math.max(0, m.yBot - m.fillY - 2).toFixed(1));
      fill.setAttribute("fill", G.ok ? fillColour(G.pull, G.zone) : "rgba(255,244,220,0.6)");
      // The zone: the risk part up to the hurt zone (or to the top), the hurt zone to the top
      const c = GAUGE.collarPx;
      const band = (out, inn, y0, y1, c) => {
        const on = y0 != null && y1 != null && y1 - y0 > 1;
        out.style.display = on ? "" : "none";
        inn.style.display = on ? "" : "none";
        if (!on) return;
        out.setAttribute("x", (x0 - c).toFixed(1));
        out.setAttribute("y", y0.toFixed(1));
        out.setAttribute("width", m.w + 2 * c);
        out.setAttribute("height", (y1 - y0).toFixed(1));
        inn.setAttribute("x", (x0 + 2).toFixed(1));
        inn.setAttribute("y", Math.max(y0, m.yTop + 2).toFixed(1));
        inn.setAttribute("width", m.w - 4);
        inn.setAttribute("height", Math.max(0, y1 - Math.max(y0, m.yTop + 2)).toFixed(1));
      };
      band(riskCollar, riskIn, m.riskY == null ? null : m.hurtY ?? m.yTop - 3, m.riskY, GAUGE.riskCollarPx);
      band(hurtCollar, hurtIn, m.hurtY == null ? null : m.yTop - 3, m.hurtY, c);
      const inHurt = G.zone && G.zone.state === "hurt";
      hurtCollar.setAttribute("stroke-width", inHurt ? 3 : 2);
      hurtCollar.setAttribute("stroke", inHurt ? FACE : INK);
      for (const e of hurtEdge) {
        e.style.display = m.hurtY == null ? "none" : "";
        if (m.hurtY != null)
          line(e, [
            [x0 - c - 3, m.hurtY],
            [x0 + m.w + c + 3, m.hurtY],
          ]);
      }
      // The cap of a full pull: for a launcher with no hurt zone (the zone's edge is the limit)
      for (const e of full) {
        e.style.display = m.hurtY == null ? "" : "none";
        line(e, [
          [x0 - 4, m.fullY],
          [x0 + m.w + 4, m.fullY],
        ]);
      }
      const gh = G.ghost;
      for (const e of [notch, ghostBar, ghostTri]) e.style.display = gh ? "" : "none";
      if (gh) {
        const pts = (p) => p.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
        notch.setAttribute("points", pts(gh.notch));
        notch.setAttribute("fill", gh.colour);
        // On the meter: a notch at its left side, pointing in, and a line across in the result's colour
        const k = GAUGE.ghostHalfPx;
        const gx = x0 - c - 2; // clear of the zone's collar
        ghostTri.setAttribute("points", pts([[gx, gh.y], [gx - 1.7 * k, gh.y - k], [gx - 1.7 * k, gh.y + k]]));
        ghostTri.setAttribute("fill", gh.colour);
        line(ghostBar, [
          [x0 + 1, gh.y],
          [x0 + m.w - 1, gh.y],
        ]);
        ghostBar.setAttribute("stroke", gh.colour);
      }
      // The top bar: the angle and the pull, and the last shot's
      const n = aimNumbers(G.angleDeg, G.pull);
      const gn = gh ? aimNumbers(gh.angleDeg, gh.pull) : null;
      const text = `${n.deg}|${n.pct}|${gn ? `${gn.deg}|${gn.pct}|${gh.colour}` : ""}`;
      if (text !== lastText) {
        lastText = text;
        readNow.textContent = `${n.deg}° · ${n.pct}%`;
        readLast.hidden = !gn;
        if (gn) {
          readDot.style.background = gh.colour;
          readLastText.textContent = `last ${gn.deg}° · ${gn.pct}%`;
        }
      }
      readout.hidden = false;
    },
  };
}
