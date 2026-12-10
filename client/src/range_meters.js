/**
 * The Range's meters: his speed and the force of each hit, against marks that mean something on the
 * stage. The owner (2026-12-09, while he played): "need some way to see speed and force/impact on the
 * UI. 22m/s means nothing if i have no way of discerning it".
 *
 * Two bars in the top band (never over the play space), on ONE scale of speed:
 * - SPEED: his speed (the launch's speed while he aims, his speed in flight, the run's top speed after
 *   it). A green mark: the speed whose hit breaks the stage's next goal. A red mark: the speed where a
 *   hit on a wall can start to hurt him, with his gear.
 * - HIT: the force of his newest hit, held for a moment, drawn at the speed that gives that force on
 *   a wall. A green mark: the need of the goal (the goal that he hit, or the stage's next goal). A red
 *   mark: the force that the struck part could take in that hit (its limit, with his gear).
 * So a green mark stands at the same place on both bars. The fill is chalk, green past the green mark
 * (enough to break it), red past the red mark (it hurts him). A number stands small at the end.
 *
 * Every mark is a number of the server: SCENE.range.meters (server/range_meters.py). This module has
 * the model (no DOM: tests/e2e/test_range_meters.mjs) and the view (the band's box, and the card's
 * bars: client/src/hurt_readout_view.js).
 */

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

/** The top of the speed scale (m/s): the fastest of the marks and of the launcher, with room, rounded up. */
export function scaleMax(marks, launcherTop = 0) {
  const top = Math.max(METERS.scaleFloor, num(launcherTop) || 0, num(marks?.hurt_mps) || 0, num(marks?.break_mps) || 0);
  return Math.ceil((top * METERS.scaleRoom) / METERS.scaleRound) * METERS.scaleRound;
}

const clamp01 = (x) => Math.max(0, Math.min(1, x));

/** The tone of a speed: "hurt" past the hurt mark, "break" past the break mark, else "calm". */
export function speedTone(v, marks) {
  const hurt = num(marks?.hurt_mps);
  const brk = num(marks?.break_mps);
  if (hurt != null && v >= hurt) return "hurt";
  if (brk != null && v >= brk) return "break";
  return "calm";
}

/**
 * The tone of a hit: "hurt" when the struck part passed its limit, "break" when it broke the goal.
 * A hit with the force but no break (he was out before it: a knocked-out Boop breaks nothing) stays
 * calm: its fill passes the green mark, its colour says that nothing broke.
 */
export function hitTone(hit) {
  if (!hit) return "calm";
  if ((Number(hit.share) || 0) >= 1) return "hurt";
  if (hit.broke) return "break";
  return "calm";
}

/** A force (N) as the bar's text: "850 N", "3.2 kN". */
export function fmtForce(n) {
  const f = Math.max(0, Number(n) || 0);
  return f >= 1000 ? `${(f / 1000).toFixed(1)} kN` : `${Math.round(f)} N`;
}

/**
 * The model of the speed bar. ``v``: the speed to show (m/s). ``ghost``: true while he aims (the
 * launch's speed: a lighter fill). Returns {fill, tone, marks: [{at, kind}], text, max}.
 */
export function speedBar(v, marks, max, ghost = false) {
  const out = { fill: clamp01((Number(v) || 0) / max), tone: speedTone(Number(v) || 0, marks), ghost, marks: [], text: `${Math.round(Number(v) || 0)} m/s`, max };
  const brk = num(marks?.break_mps);
  const hurt = num(marks?.hurt_mps);
  if (brk != null) out.marks.push({ at: clamp01(brk / max), kind: "break" });
  if (hurt != null) out.marks.push({ at: clamp01(hurt / max), kind: "hurt" });
  return out;
}

/**
 * The model of the hit bar for a hit (SCENE.range.meters.hit or last_run.meters.hit), or none. Its
 * fill is the hit's force at the speed that gives that force (so the green mark stands where it
 * stands on the speed bar). ``level``: 1 = the whole hit, down to 0 as it fades.
 */
export function hitBar(hit, marks, max, level = 1) {
  const need = hit && Number(hit.need_n) > 0 ? Number(hit.need_n) : Number(marks?.need_n) || 0;
  const lim = hit ? num(hit.lim_n) : num(marks?.hurt_mps) != null ? forceAt(marks.hurt_mps, marks) : null;
  const force = hit ? Number(hit.force_n) || 0 : 0;
  const out = {
    fill: hit ? clamp01(speedForForce(force, marks) / max) * clamp01(level) : 0,
    tone: hit ? hitTone(hit) : "calm",
    marks: [],
    text: hit ? fmtForce(force) : "",
    force,
    need,
    lim,
  };
  if (need > 0) out.marks.push({ at: clamp01(speedForForce(need, marks) / max), kind: "break" });
  if (lim != null) out.marks.push({ at: clamp01(speedForForce(lim, marks) / max), kind: "hurt" });
  return out;
}

// ---------------------------------------------------------------------------
// The view
// ---------------------------------------------------------------------------

const CSS = `
.rm-box{pointer-events:none;display:flex;flex-direction:column;justify-content:center;gap:5px;flex-shrink:0;height:34px;box-sizing:border-box;
padding:0 10px;border-radius:10px;background:var(--rg-ink2,#3a2e27);color:var(--rg-chalk,#fff4dc)}
.rm-box[hidden]{display:none}
.rm-row{display:flex;align-items:center;gap:7px;height:11px}
.rm-row svg{flex:0 0 auto;width:13px;height:11px;display:block}
.rm-bar{position:relative;width:var(--rm-w,150px);height:7px;border-radius:4px;background:rgba(255,244,220,0.16)}
.rm-fill{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:${TONE_COL.calm}}
.rm-fill.ghost{opacity:0.55}
.rm-mark{position:absolute;top:-3px;bottom:-3px;width:3px;margin-left:-1.5px;border-radius:1.5px;box-shadow:0 0 0 1px rgba(27,18,12,0.55)}
.rm-mark.break{background:${TONE_COL.break}}
.rm-mark.hurt{background:${TONE_COL.hurt}}
.rm-mark[hidden]{display:none}
.rm-peak{position:absolute;top:-2px;bottom:-2px;width:2px;margin-left:-1px;background:rgba(255,244,220,0.7)}
.rm-peak[hidden]{display:none}
.rm-text{min-width:44px;font:800 11px/1 var(--rg-font,system-ui);font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--rg-mute,#cdbfa6)}
.rm-card{display:flex;flex-direction:column;gap:7px;margin:10px 0 0;padding:8px 10px;border-radius:11px;background:var(--rg-paper2,#f2e4c5)}
.rm-card .rm-row{height:12px}
.rm-card .rm-bar{flex:1 1 auto;width:auto;height:8px;background:rgba(43,33,28,0.13)}
.rm-card .rm-fill.calm{background:#8a7a68}
.rm-card .rm-text{color:var(--rg-ink,#2b211c);min-width:52px;text-align:right}
.rm-card .rm-mark{box-shadow:0 0 0 1px rgba(255,255,255,0.8)}
`;

let cssDone = false;
function addCss(doc) {
  if (cssDone || !doc) return;
  cssDone = true;
  const st = doc.createElement("style");
  st.id = "range-meters-css";
  st.textContent = CSS;
  doc.head.appendChild(st);
}

/** The bars' small pictures: speed lines, and a burst. */
const ICON_SPEED = `<svg viewBox="0 0 13 11" aria-hidden="true"><path d="M1 2.5h6M3 5.5h8M1 8.5h6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`;
const ICON_HIT = `<svg viewBox="0 0 13 11" aria-hidden="true"><path d="M6.5 0.5l1.2 3.1 3.3-0.9-1.9 2.8 2.6 2-3.3 0.3 0.1 3.2-2-2.6-2 2.6 0.1-3.2-3.3-0.3 2.6-2-1.9-2.8 3.3 0.9z" fill="currentColor"/></svg>`;

function barEls(doc, icon) {
  const row = doc.createElement("div");
  row.className = "rm-row";
  const ic = doc.createElement("span");
  ic.innerHTML = icon;
  const bar = doc.createElement("div");
  bar.className = "rm-bar";
  const fill = doc.createElement("div");
  fill.className = "rm-fill";
  const brk = doc.createElement("div");
  brk.className = "rm-mark break";
  const hurt = doc.createElement("div");
  hurt.className = "rm-mark hurt";
  const peak = doc.createElement("div");
  peak.className = "rm-peak";
  peak.hidden = true;
  bar.append(fill, peak, brk, hurt);
  const text = doc.createElement("span");
  text.className = "rm-text";
  row.append(ic.firstChild, bar, text);
  return { row, fill, brk, hurt, peak, text };
}

function paint(b, m, light = false) {
  b.fill.style.width = `${(100 * m.fill).toFixed(2)}%`;
  b.fill.style.background = light && m.tone === "calm" ? "" : TONE_COL[m.tone];
  b.fill.className = `rm-fill ${m.tone}${m.ghost ? " ghost" : ""}`;
  const mk = (el, kind) => {
    const x = m.marks.find((q) => q.kind === kind);
    el.hidden = !x;
    if (x) el.style.left = `${(100 * x.at).toFixed(2)}%`;
  };
  mk(b.brk, "break");
  mk(b.hurt, "hurt");
  b.text.textContent = m.text;
}

/**
 * The meters' box for the top band. ``update(input, nowMs)`` each frame, with
 * {phase, aiming, speed, launcherTop, marks, hit, runHit, top}; ``state()`` for the proofs.
 */
export function createMeters(doc) {
  addCss(doc);
  const el = doc.createElement("div");
  el.className = "rm-box";
  el.id = "range-meters";
  el.hidden = true;
  const sp = barEls(doc, ICON_SPEED);
  const hb = barEls(doc, ICON_HIT);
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
    const marks = input.marks;
    const max = scaleMax(marks, input.launcherTop);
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
    paint(sp, sm);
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
    const hm = hitBar(showHit, marks, max, level);
    paint(hb, hm);
    const peak = input.phase === "flight" ? input.runHit : null;
    hb.peak.hidden = !peak;
    if (peak) hb.peak.style.left = `${(100 * clamp01(speedForForce(peak.force_n, marks) / max)).toFixed(2)}%`;
    last = { max, speed: sm, hit: hm, n: showHit ? showHit.n : -1 };
  }

  return {
    el,
    update,
    state: () => (last && !el.hidden ? JSON.parse(JSON.stringify(last)) : null),
  };
}

/**
 * The card's two bars (the run's top speed and the hit that decided it: server/range_meters.py
 * HitMeter.run_hit), on the same scale and marks as the band's. ``meters``: last_run.meters.
 * Returns an element, or null.
 */
export function cardMeters(doc, meters, launcherTop = 0) {
  if (!meters || !meters.marks || !Array.isArray(meters.marks.v) || !meters.marks.v.length) return null;
  addCss(doc);
  const box = doc.createElement("div");
  box.className = "rm-card";
  const max = scaleMax(meters.marks, launcherTop);
  const sp = barEls(doc, ICON_SPEED);
  paint(sp, speedBar(Number(meters.top_speed_mps) || 0, meters.marks, max), true);
  box.append(sp.row);
  if (meters.hit) {
    const hb = barEls(doc, ICON_HIT);
    paint(hb, hitBar(meters.hit, meters.marks, max), true);
    box.append(hb.row);
  }
  return box;
}
