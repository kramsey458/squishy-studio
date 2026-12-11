/**
 * The Range's meters: his speed and the force of each hit, against marks that mean something on the
 * stage. The owner (2026-12-09, while he played): "need some way to see speed and force/impact on the
 * UI. 22m/s means nothing if i have no way of discerning it".
 *
 * Two bars in a row of their own in the top band (never over the play space), on ONE scale of speed:
 * - SPEED: his speed (the launch's speed while he aims, his speed in flight, the run's top speed after
 *   it). A green mark: the speed whose hit breaks the stage's next goal. A red mark: the speed where a
 *   hit on a wall can start to hurt him, with his gear.
 * - HIT: the force of his newest hit, held for a moment, drawn at the speed that gives that force on
 *   a wall. A green mark: the need of the goal (the goal that he hit, or the stage's next goal). A red
 *   mark: the force that the struck part could take in that hit (its limit, with his gear).
 * So a green mark stands at the same place on both bars. Each mark has a picture above it: the green
 * mark the goal that it breaks (bricks, glass, the door...), the red mark Boop knocked out. A number
 * stands at the end.
 *
 * The colours tell what happened, never what could happen (the owner, 2026-12-09: a player reads red
 * as "bad", and a run that ends whole must not leave a red bar):
 * - the speed's fill is plain, and green past the green mark (fast enough to break the goal). It is
 *   never red: its red mark says "a hit on a hard surface at this speed hurts him", and nothing was
 *   hit yet. The mark and its picture carry that;
 * - the hit's fill is green only for a hit on the goal that met the goal's need, and red only for a
 *   hit that did hurt him (the struck part passed its limit). Any other hit is plain;
 * - the card's bars of a run that ended whole have no red.
 *
 * The marks follow the pose that the player holds now, in the pull and in flight (a brace puts his
 * hit through his head and counts more on a goal: server/range_meters.py "poses"). A hit keeps the
 * marks of the pose that he held when it came.
 *
 * Every mark is a number of the server: SCENE.range.meters (server/range_meters.py). This module has
 * the model (no DOM: tests/e2e/test_range_meters.mjs) and the view (the band's box, and the card's
 * bars: client/src/hurt_readout_view.js).
 */

import { MATERIALS } from "./range_look/palette.js";

export const METERS = Object.freeze({
  holdS: 1.4, // a hit stays on the bar this long ...
  fadeS: 0.6, // ... then goes down in this long
  smoothS: 0.06, // the speed's fill follows his speed with this time constant (no jitter)
  scaleFloor: 10, // the scale is at least this fast (m/s)
  scaleRound: 5, // and ends on a multiple of this
  scaleRoom: 1.12, // and is this much more than the fastest of its marks and of the launcher
});

/** The colours of the tones (range_look/ui_css.js UI: go, hurt). */
export const TONE_COL = Object.freeze({ calm: "#fff4dc", break: "#3f9d62", hurt: "#cf4a2f" });

/** A number, or null (null, undefined and "" are no number: a mark that the stage does not have). */
const num = (x) => (x == null || x === "" || !Number.isFinite(Number(x)) ? null : Number(x));

/** A straight line between the rows; past the ends, the line of the two end rows (server/range_meters.py _interp). */
function interp(x, xs, ys) {
  const n = Math.min(xs.length, ys.length);
  if (n === 0) return 0;
  if (n === 1) return Number(ys[0]);
  let i = 0;
  if (x >= xs[n - 1]) i = n - 2;
  else if (x > xs[0]) {
    while (i < n - 2 && xs[i + 1] < x) i++;
  }
  const x0 = Number(xs[i]);
  const x1 = Number(xs[i + 1]);
  const t = (x - x0) / Math.max(1e-9, x1 - x0);
  return Number(ys[i]) + (Number(ys[i + 1]) - Number(ys[i])) * t;
}

/** The speed (m/s) of a hit on a wall that gives ``forceN`` (the marks' table: server/range_meters.py speed_for_force). */
export function speedForForce(forceN, marks) {
  const v = marks?.v || [];
  const f = marks?.force_n || [];
  if (!v.length) return 0;
  return Math.max(0, interp(Number(forceN) || 0, f, v));
}

/** The force (N) of a hit on a wall at ``v`` m/s (server/range_meters.py force_at). */
export function forceAt(v, marks) {
  const vs = marks?.v || [];
  const f = marks?.force_n || [];
  if (!vs.length) return 0;
  return Math.max(0, interp(Number(v) || 0, vs, f));
}

/**
 * The marks with the key of ``pose`` down ("spread", "ball", "brace", "air"): the stage's marks with
 * that pose's own (SCENE.range.meters.marks.poses). No pose, or a pose with no marks: the marks as
 * they are. The result names its pose.
 */
export function marksFor(marks, pose = "") {
  const pm = pose && marks?.poses ? marks.poses[pose] : null;
  if (!marks || !pm) return marks ? { ...marks, pose: "" } : marks;
  return { ...marks, ...pm, pose };
}

/**
 * The top of the speed scale (m/s): the fastest of the marks (of each pose: the scale does not move
 * when a key goes down) and of the launcher, with room, rounded up.
 */
export function scaleMax(marks, launcherTop = 0) {
  let top = Math.max(METERS.scaleFloor, num(launcherTop) || 0, num(marks?.hurt_mps) || 0, num(marks?.break_mps) || 0);
  for (const pm of Object.values(marks?.poses || {})) top = Math.max(top, num(pm?.hurt_mps) || 0, num(pm?.break_mps) || 0);
  return Math.ceil((top * METERS.scaleRoom) / METERS.scaleRound) * METERS.scaleRound;
}

const clamp01 = (x) => Math.max(0, Math.min(1, x));

/**
 * The tone of a speed: "break" past the break mark (fast enough to break the goal), else "calm".
 * Never "hurt": a speed hurts nobody until he hits something (the hit bar shows that).
 */
export function speedTone(v, marks) {
  const brk = num(marks?.break_mps);
  if (brk != null && v >= brk) return "break";
  return "calm";
}

/**
 * The tone of a hit: "hurt" when it hurt him (the struck part passed its limit), "break" when it
 * was on a goal and met the goal's need, else "calm". A hit on a wall that is not the goal stays
 * plain, however hard: it broke nothing. ``whole``: the run ended whole (the card): never "hurt".
 */
export function hitTone(hit, whole = false) {
  if (!hit) return "calm";
  if (!whole && (Number(hit.share) || 0) >= 1) return "hurt";
  const need = Number(hit.need_n) || 0;
  if (need > 0 && (hit.broke || (Number(hit.force_n) || 0) >= need)) return "break";
  return "calm";
}

/** A force (N) as the bar's text: "850 N", "3.2 kN". */
export function fmtForce(n) {
  const f = Math.max(0, Number(n) || 0);
  return f >= 1000 ? `${(f / 1000).toFixed(1)} kN` : `${Math.round(f)} N`;
}

/**
 * The model of the speed bar. ``v``: the speed to show (m/s). ``ghost``: true while he aims (the
 * launch's speed: a lighter fill). Returns {fill, tone, marks: [{at, kind, goal}], text, max}.
 */
export function speedBar(v, marks, max, ghost = false) {
  const out = { fill: clamp01((Number(v) || 0) / max), tone: speedTone(Number(v) || 0, marks), ghost, marks: [], text: `${Math.round(Number(v) || 0)} m/s`, max };
  const brk = num(marks?.break_mps);
  const hurt = num(marks?.hurt_mps);
  if (brk != null) out.marks.push({ at: clamp01(brk / max), kind: "break", goal: String(marks?.goal || "") });
  if (hurt != null) out.marks.push({ at: clamp01(hurt / max), kind: "hurt" });
  return out;
}

/**
 * The model of the hit bar for a hit (SCENE.range.meters.hit or last_run.meters.hit), or none. Its
 * fill is the hit's force at the speed that gives that force (so the green mark stands where it
 * stands on the speed bar). ``level``: 1 = the whole hit, down to 0 as it fades. ``whole``: the
 * run ended whole (the card's bar has no red).
 */
export function hitBar(hit, marks, max, level = 1, whole = false) {
  const own = hit && Number(hit.need_n) > 0;
  const need = own ? Number(hit.need_n) : Number(marks?.need_n) || 0;
  const goal = own ? String(hit.key || "") : String(marks?.goal || "");
  const lim = hit ? num(hit.lim_n) : num(marks?.hurt_mps) != null ? forceAt(marks.hurt_mps, marks) : null;
  const force = hit ? Number(hit.force_n) || 0 : 0;
  const out = {
    fill: hit ? clamp01(speedForForce(force, marks) / max) * clamp01(level) : 0,
    tone: hit ? hitTone(hit, whole) : "calm",
    marks: [],
    text: hit ? fmtForce(force) : "",
    force,
    need,
    lim,
  };
  if (need > 0) out.marks.push({ at: clamp01(speedForForce(need, marks) / max), kind: "break", goal });
  if (lim != null) out.marks.push({ at: clamp01(speedForForce(lim, marks) / max), kind: "hurt" });
  return out;
}

// ---------------------------------------------------------------------------
// The pictures
// ---------------------------------------------------------------------------

const hex = (n) => `#${Number(n).toString(16).padStart(6, "0")}`;
const INK = "#2b211c";
const sv = (body, vb = 20) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${vb} ${vb}" aria-hidden="true">${body}</svg>`;

/** The look of each goal on the green mark's picture (the stage's own materials: palette.js). */
const GOAL_LOOK = Object.freeze({ door: "cardboard", glass: "glass", bricks: "brick", shutter: "wood", timber: "timber", bell: "target", drum: "drum" });

/** The picture of a goal (the thing that the green mark breaks), on a 20 grid. */
export function goalIcon(key) {
  const look = GOAL_LOOK[key] || "slab";
  const m = MATERIALS[look] || MATERIALS.concrete;
  const slab = (lines, lineCol, w = 1.3) =>
    `<rect x="3" y="2.5" width="14" height="15" rx="1.6" fill="${hex(m.base)}" stroke="${INK}" stroke-width="1.3"/>` +
    (lines ? `<path d="${lines}" fill="none" stroke="${lineCol}" stroke-width="${w}" stroke-linecap="round"/>` : "");
  if (look === "brick") return sv(slab("M3.6 7.5H16.4M3.6 12.5H16.4M9 2.9V7.5M13 7.5V12.5M6.5 7.5V12.5M9.5 12.5V17.1", "#f3dcc8", 1.2));
  if (look === "glass") return sv(slab("M6 14l4-8M9.5 15l3-6", "#ffffff", 1.4));
  if (look === "cardboard") return sv(slab("M3.6 10q1.6-2 3.2 0t3.2 0 3.2 0 3.2 0", hex(m.shade), 1.1) + `<circle cx="14" cy="13.8" r="1.1" fill="${INK}"/>`);
  if (look === "wood" || look === "timber") return sv(slab("M3.6 7.3H16.4M3.6 12.2H16.4", hex(m.shade), 1.2));
  if (look === "target") return sv(`<circle cx="10" cy="10" r="8" fill="#e8502c" stroke="${INK}" stroke-width="1.3"/><circle cx="10" cy="10" r="5.2" fill="#fff4dc"/><circle cx="10" cy="10" r="2.5" fill="#e8502c"/>`);
  if (look === "drum") return sv(`<path d="M3.5 5.5v9c0 1.7 2.9 3 6.5 3s6.5-1.3 6.5-3v-9" fill="#c0392b" stroke="${INK}" stroke-width="1.3"/><ellipse cx="10" cy="5.5" rx="6.5" ry="2.6" fill="#f3e7cc" stroke="${INK}" stroke-width="1.3"/>`);
  return sv(slab("", ""));
}

/** The red mark's picture: Boop knocked out (crossed eyes). */
export const HURT_ICON = sv(
  `<circle cx="10" cy="10.5" r="8" fill="#f39a52" stroke="${INK}" stroke-width="1.3"/>` +
    `<path d="M5.4 7.4l2.8 2.8M8.2 7.4l-2.8 2.8M11.8 7.4l2.8 2.8M14.6 7.4l-2.8 2.8" stroke="${INK}" stroke-width="1.5" stroke-linecap="round"/>` +
    `<path d="M7 14.6q3-1.8 6 0" fill="none" stroke="${INK}" stroke-width="1.4" stroke-linecap="round"/>`,
);

/** The speed bar's picture: a speedometer. */
export const SPEED_ICON = sv(
  `<path d="M3 17a9 9 0 0 1 18 0" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/>` +
    `<path d="M6.2 10.6l1.5 1.2M12 7.7v2M17.8 10.6l-1.5 1.2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>` +
    `<path d="M12 17l5-6.5" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/><circle cx="12" cy="17" r="2.2" fill="currentColor"/>`,
  24,
);

/** The hit bar's picture: a burst against a wall. */
export const HIT_ICON = sv(
  `<rect x="18.5" y="2.5" width="4" height="19" rx="1" fill="currentColor"/>` +
    `<path d="M16.8 12l-3.2 1.4 1.6 3.3-3.5-.9-.9 3.6-1.9-3.1-3 2.1.6-3.6-3.6-.5 2.9-2.2-2.4-2.8 3.6-.2-.2-3.7 2.9 2.2 1.6-3.3 1.2 3.5 3.4-1.2-1.8 3.2z" fill="currentColor"/>`,
  24,
);

// ---------------------------------------------------------------------------
// The view
// ---------------------------------------------------------------------------

const BAR_W = 320; // the band's bars (px): the card's bars take the card's width
const TAG = 22; // a mark's picture (px)

const CSS = `
.rm-box{position:fixed;left:10px;z-index:14;pointer-events:none;display:flex;align-items:flex-end;gap:26px;height:54px;box-sizing:border-box;
padding:0 14px 6px 10px;border-radius:12px;background:var(--rg-ink2,#3a2e27);color:var(--rg-chalk,#fff4dc)}
.rm-box[hidden]{display:none}
.rm-row{display:flex;align-items:center;gap:9px}
.rm-ic{flex:0 0 auto;width:24px;height:24px;display:block;color:var(--rg-chalk,#fff4dc)}
.rm-ic svg{width:24px;height:24px;display:block}
.rm-bar{position:relative;flex:0 0 auto;width:${BAR_W}px;height:20px;border-radius:6px;background:rgba(255,244,220,0.16)}
.rm-fill{position:absolute;left:0;top:0;bottom:0;border-radius:6px;background:${TONE_COL.calm}}
.rm-fill.ghost{opacity:0.55}
.rm-mark{position:absolute;top:-4px;bottom:-4px;width:4px;margin-left:-2px;border-radius:2px;box-shadow:0 0 0 1px rgba(27,18,12,0.6)}
.rm-mark.break{background:${TONE_COL.break}}
.rm-mark.hurt{background:${TONE_COL.hurt}}
.rm-mark[hidden]{display:none}
.rm-tag{position:absolute;bottom:calc(100% + 1px);left:50%;width:${TAG}px;height:${TAG}px;margin-left:-${TAG / 2}px;box-sizing:border-box;padding:2px;border-radius:50%;
background:#fff4dc;border:2.5px solid currentColor}
.rm-mark.break .rm-tag{color:${TONE_COL.break}}
.rm-mark.hurt .rm-tag{color:${TONE_COL.hurt}}
.rm-tag svg{width:100%;height:100%;display:block}
.rm-peak{position:absolute;top:-2px;bottom:-2px;width:3px;margin-left:-1.5px;background:rgba(255,244,220,0.75)}
.rm-peak[hidden]{display:none}
.rm-text{min-width:66px;font:800 15px/1 var(--rg-font,system-ui);font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--rg-chalk,#fff4dc)}
.rm-card{display:flex;flex-direction:column;gap:6px;margin:10px 0 0;padding:4px 10px 9px;border-radius:11px;background:var(--rg-paper2,#f2e4c5)}
.rm-card .rm-row{padding-top:${TAG + 3}px}
.rm-card .rm-ic{color:var(--rg-ink,#2b211c)}
.rm-card .rm-bar{flex:1 1 auto;width:auto;background:rgba(43,33,28,0.13)}
.rm-card .rm-fill.calm{background:#8a7a68}
.rm-card .rm-text{color:var(--rg-ink,#2b211c);min-width:58px;text-align:right}
.rm-card .rm-mark{box-shadow:0 0 0 1px rgba(255,255,255,0.85)}
`;

let cssDone = false;
function addCss(doc) {
  if (cssDone || !doc || !doc.head) return;
  cssDone = true;
  const st = doc.createElement("style");
  st.id = "range-meters-css";
  st.textContent = CSS;
  doc.head.appendChild(st);
}

function markEls(doc, kind) {
  const mark = doc.createElement("div");
  mark.className = `rm-mark ${kind}`;
  const tag = doc.createElement("span");
  tag.className = "rm-tag";
  mark.append(tag);
  return { mark, tag, key: null };
}

function barEls(doc, icon) {
  const row = doc.createElement("div");
  row.className = "rm-row";
  const ic = doc.createElement("span");
  ic.className = "rm-ic";
  ic.innerHTML = icon;
  const bar = doc.createElement("div");
  bar.className = "rm-bar";
  const fill = doc.createElement("div");
  fill.className = "rm-fill";
  const brk = markEls(doc, "break");
  const hurt = markEls(doc, "hurt");
  const peak = doc.createElement("div");
  peak.className = "rm-peak";
  peak.hidden = true;
  bar.append(fill, peak, brk.mark, hurt.mark);
  const text = doc.createElement("span");
  text.className = "rm-text";
  row.append(ic, bar, text);
  return { row, fill, brk, hurt, peak, text };
}

/**
 * Where the two marks' pictures stand (px from their marks): side by side when the marks are
 * closer than a picture's width, so both pictures stay whole. Returns {break, hurt}.
 */
export function tagShift(brkAt, hurtAt, wPx) {
  if (brkAt == null || hurtAt == null) return { break: 0, hurt: 0 };
  const dx = (hurtAt - brkAt) * wPx;
  const gap = TAG + 2;
  if (Math.abs(dx) >= gap) return { break: 0, hurt: 0 };
  const push = (gap - Math.abs(dx)) / 2;
  const sgn = dx >= 0 ? 1 : -1;
  return { break: -sgn * push, hurt: sgn * push };
}

function paint(b, m, wPx, light = false) {
  b.fill.style.width = `${(100 * m.fill).toFixed(2)}%`;
  b.fill.style.background = light && m.tone === "calm" ? "" : TONE_COL[m.tone];
  b.fill.className = `rm-fill ${m.tone}${m.ghost ? " ghost" : ""}`;
  const bk = m.marks.find((q) => q.kind === "break");
  const hu = m.marks.find((q) => q.kind === "hurt");
  const sh = tagShift(bk ? bk.at : null, hu ? hu.at : null, wPx);
  const put = (el, x, icon, key, dx) => {
    el.mark.hidden = !x;
    if (!x) return;
    el.mark.style.left = `${(100 * x.at).toFixed(2)}%`;
    el.tag.style.transform = dx ? `translateX(${dx.toFixed(1)}px)` : "";
    if (el.key !== key) {
      el.key = key;
      el.tag.innerHTML = icon;
    }
  };
  put(b.brk, bk, bk ? goalIcon(bk.goal) : "", bk ? `g:${bk.goal}` : "", sh.break);
  put(b.hurt, hu, HURT_ICON, "hurt", sh.hurt);
  b.text.textContent = m.text;
}

/**
 * The meters' row (its own row of the top band: range_mode.js places it). ``update(input, nowMs)``
 * each frame, with {phase, aiming, speed, launcherTop, marks, pose, hit, runHit, top, whole}:
 * ``pose`` is the pose that the player holds now ("" for none), ``whole`` (the tally) that the run
 * ended whole. ``state()`` for the proofs. ``HEIGHT``: the row's height (px), for the band.
 */
export function createMeters(doc) {
  addCss(doc);
  const el = doc.createElement("div");
  el.className = "rm-box";
  el.id = "range-meters";
  el.hidden = true;
  const sp = barEls(doc, SPEED_ICON);
  const hb = barEls(doc, HIT_ICON);
  el.append(sp.row, hb.row);
  let vSmooth = 0;
  let lastMs = 0;
  let shown = null; // {hit, at}: the hit on the bar
  let skipN = -1; // a softer hit that came during the hold of a harder one
  let last = null;

  function update(input, nowMs = 0) {
    if (!input || !input.marks) {
      el.hidden = true;
      last = null;
      return;
    }
    el.hidden = false;
    const dt = lastMs > 0 ? Math.min(0.2, Math.max(0, (nowMs - lastMs) / 1000)) : 0;
    lastMs = nowMs;
    const base = input.marks;
    const max = scaleMax(base, input.launcherTop);
    const marks = marksFor(base, input.pose || "");
    // The speed: the launch's speed while he aims, his speed in flight, the run's top speed after it
    let v = 0;
    let ghost = false;
    if (input.phase === "flight") {
      const k = dt > 0 ? 1 - Math.exp(-dt / METERS.smoothS) : 1;
      vSmooth += (Math.max(0, Number(input.speed) || 0) - vSmooth) * k;
      v = vSmooth;
    } else if (input.phase === "tally") {
      v = Math.max(0, Number(input.top) || 0);
      vSmooth = v;
    } else if (input.aiming) {
      v = Math.max(0, Number(input.speed) || 0);
      ghost = true;
      vSmooth = 0;
    } else {
      vSmooth = 0;
    }
    const sm = speedBar(v, marks, max, ghost);
    if (!input.aiming && input.phase !== "flight" && input.phase !== "tally") sm.text = "";
    paint(sp, sm, BAR_W);
    // The hit: a new one jumps in, holds, then goes down. A softer hit during the hold of a harder
    // one does not take its place (a landing just after a wall hit). The run's hardest stays as a
    // thin tick while he flies.
    const hit = input.phase === "flight" ? input.hit || null : null;
    if (input.phase !== "flight") {
      shown = null;
      skipN = -1;
    } else if (hit) {
      if (shown && hit.n === shown.hit.n) shown.hit = hit; // the same hit, its force still rising
      else if (hit.n !== skipN) {
        const age = shown ? (nowMs - shown.at) / 1000 : Infinity;
        if (!shown || age > METERS.holdS || (Number(hit.force_n) || 0) >= (Number(shown.hit.force_n) || 0)) shown = { hit, at: nowMs };
        else skipN = hit.n;
      }
    }
    let level = 0;
    let showHit = null;
    if (input.phase === "tally" && input.runHit) {
      showHit = input.runHit;
      level = 1;
    } else if (shown) {
      const age = (nowMs - shown.at) / 1000;
      level = age <= METERS.holdS ? 1 : Math.max(0, 1 - (age - METERS.holdS) / METERS.fadeS);
      showHit = level > 0 ? shown.hit : null;
    }
    // A hit keeps the marks of the pose that he held when it came (server/range_meters.py HitMeter)
    const hMarks = showHit && showHit.pose != null ? marksFor(base, showHit.pose) : marks;
    const hm = hitBar(showHit, hMarks, max, level, input.phase === "tally" && Boolean(input.whole));
    paint(hb, hm, BAR_W);
    const peak = input.phase === "flight" ? input.runHit : null;
    hb.peak.hidden = !peak;
    if (peak) hb.peak.style.left = `${(100 * clamp01(speedForForce(peak.force_n, marksFor(base, peak.pose || "")) / max)).toFixed(2)}%`;
    last = { max, pose: marks.pose || "", speed: sm, hit: hm, n: showHit ? showHit.n : -1 };
  }

  return {
    el,
    update,
    HEIGHT: 54,
    state: () => (last && !el.hidden ? JSON.parse(JSON.stringify(last)) : null),
  };
}

/**
 * The models of the card's two bars (the run's top speed and the hit that decided it:
 * server/range_meters.py HitMeter.run_hit), on the band's scale, with the marks of the pose of that
 * hit. ``whole``: the run ended whole: no red. Returns {max, pose, speed, hit} (hit: null with no hit).
 */
export function cardBars(meters, launcherTop = 0, whole = false) {
  const max = scaleMax(meters.marks, launcherTop);
  const marks = marksFor(meters.marks, meters.hit?.pose || "");
  return {
    max,
    pose: marks.pose || "",
    speed: speedBar(Number(meters.top_speed_mps) || 0, marks, max),
    hit: meters.hit ? hitBar(meters.hit, marks, max, 1, whole) : null,
  };
}

/**
 * The card's two bars, with the band's look, scale and marks. ``meters``: last_run.meters.
 * ``wPx``: the bars' width on the card (for the marks' pictures). ``whole``: the run ended whole.
 * Returns an element, or null.
 */
export function cardMeters(doc, meters, launcherTop = 0, wPx = 270, whole = false) {
  if (!meters || !meters.marks || !Array.isArray(meters.marks.v) || !meters.marks.v.length) return null;
  addCss(doc);
  const box = doc.createElement("div");
  box.className = "rm-card";
  const m = cardBars(meters, launcherTop, whole);
  const sp = barEls(doc, SPEED_ICON);
  paint(sp, m.speed, wPx, true);
  box.append(sp.row);
  if (m.hit) {
    const hb = barEls(doc, HIT_ICON);
    paint(hb, m.hit, wPx, true);
    box.append(hb.row);
  }
  return box;
}
