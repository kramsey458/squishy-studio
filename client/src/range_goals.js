/**
 * The Range's goals (docs/RANGE.md section 7, "The goals"), 2026-12-08: six tracks (distance, the
 * Far Field's distance, top force, airtime, clean landing, the pose stages), four medals each. A medal pays money
 * one time.
 *
 * The tracks, the values to reach and the pay are the server's (server/range_goals.py GOALS, one
 * home; SCENE.range.wallet.goals). This file draws them:
 *
 * - the "Goals" control of the top bar (a dot after a new medal, until the player opens the page);
 * - the goals page: one row for each track with its four medals. A medal that he has is in its
 *   colour with a tick. The next one has its bar and what is missing. Each later one is a dark
 *   outline (the shop's shelves use the same three states);
 * - a strip of medals for the Stages list: the top medal of each track. A press opens the page.
 *
 * The Band Crew (server/range_far.py CREW_AT_KM, SCENE.range.wallet.goals.crew) has a row of its
 * own under the tracks: the Far Field's odometer and the crew's levels. It pays no money. It is
 * the reward of the far distances: each level strings stretch bands one lap farther out.
 *
 * goalsModel is plain logic (node tests: tests/e2e/test_range_logic.mjs); createGoals draws it.
 */

import { fmtDistance } from "./range_far.js";
import { dollars } from "./range_logic.js";
import { glyph } from "./range_look/ui_icons.js";
import { UI } from "./range_look/ui_css.js";

/** The layout and the words. Change these, not the code. */
export const GOALS_UI = Object.freeze({
  title: "Goals",
  // A medal's metal: [the disc, its light, its dark]
  metals: Object.freeze({
    bronze: Object.freeze(["#c8803f", "#eab07a", "#8e5424"]),
    silver: Object.freeze(["#c3ccd4", "#eef2f5", "#7f8b97"]),
    gold: Object.freeze(["#f6b93b", "#ffe7a3", "#b97d10"]),
    platinum: Object.freeze(["#8fd6d2", "#dff7f5", "#3f8f8b"]),
  }),
  // The mark in the middle of a track's medal (a glyph of range_look/ui_icons.js)
  marks: Object.freeze({ distance: "next", far: "far", force: "power", air: "wing", landing: "check", moves: "boop" }),
  // The Band Crew's row and its lines on the run card
  crew: Object.freeze({
    name: "Band Crew",
    text: "Each flight on Your Track adds its distance to the odometer. The kilometres pay the crew: stronger far bands, and more wind for each band that he hits.",
    odo: "Odometer",
    step: "Crew {level}",
    more: "{more} more for Band Crew {level}.",
    top: "The crew is at its top level.",
    card: "Odometer {odo}. {line}",
    // The badge's colour for each level (range_far_view.js COL.crewBand: the band's colour in the world)
    colors: Object.freeze(["#e2433a", "#f2811d", "#e8c417", "#39b86c", "#8b5cf6"]),
  }),
  words: Object.freeze({
    best: "Best",
    none: "Not yet",
    top: "All four medals are his.",
    pays: "pays {price}",
    medals: "Medals",
    open: "Open the goals",
    row: "{n} in a row",
    now: "Now",
  }),
});

const fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (_m, k) => (v[k] != null ? String(v[k]) : ""));
const cap = (s) => String(s).charAt(0).toUpperCase() + String(s).slice(1);

/** A track's value in plain words: "412 m", "3,500 N", "38 s", "5 in a row". */
export function goalValue(track, value) {
  const v = Math.max(0, Number(value) || 0);
  if (track?.streak) return fill(GOALS_UI.words.row, { n: Math.round(v) });
  if (track?.count) return String(Math.round(v));
  const unit = track?.unit || "";
  const n = unit === "s" && v < 10 ? Math.round(v * 10) / 10 : Math.round(v);
  return `${n.toLocaleString("en-US")}${unit ? ` ${unit}` : ""}`;
}

/** A medal's value to reach, short (under the medal): "25 m", "1,500 N", "2 s", "5". */
export function goalAt(track, at) {
  const n = Math.round(Number(at) || 0).toLocaleString("en-US");
  return track?.count || !track?.unit ? n : `${n} ${track.unit}`;
}

/**
 * The goals as the page shows them, from ``wallet.goals`` (server/range_goals.py payload).
 * Returns {tracks, nearest, medals, max}. A track: {key, name, text, best, bestText, medals,
 * top (the name of his top medal, or ""), tiers, next, share, line}. A tier: {tier, medal, name,
 * at, atText, dollars, state}; its state is "got", "next" (the one step to take) or "later".
 * ``nearest``: {track, medal, text} of the next medal that is nearest, or null.
 */
export function goalsModel(goals) {
  const rows = Array.isArray(goals?.tracks) ? goals.tracks : [];
  const tracks = rows.map((t) => {
    const have = Math.max(0, Math.round(Number(t.medals) || 0));
    const tiers = (Array.isArray(t.tiers) ? t.tiers : []).map((x, i) => ({
      tier: i + 1,
      medal: String(x.medal || ""),
      name: `${cap(x.medal)} ${String(t.medal_name || t.name || "").toLowerCase()} medal`,
      at: Number(x.at) || 0,
      atText: goalAt(t, x.at),
      dollars: Number(x.dollars) || 0,
      state: i < have ? "got" : i === have ? "next" : "later",
    }));
    const best = Math.max(0, Number(t.best) || 0);
    return {
      key: String(t.key || ""),
      name: String(t.name || ""),
      text: String(t.text || ""),
      count: Boolean(t.count),
      // A track of runs in a row: ``now`` is the row that he has at this time (a hurt run ends it)
      streak: Boolean(t.streak),
      now: Math.max(0, Math.round(Number(t.now) || 0)),
      unit: String(t.unit || ""),
      best,
      bestText: best > 0 ? goalValue(t, best) : GOALS_UI.words.none,
      medals: Math.min(have, tiers.length),
      top: have > 0 && tiers[Math.min(have, tiers.length) - 1] ? tiers[Math.min(have, tiers.length) - 1].medal : "",
      tiers,
      next: t.next ? { medal: String(t.next.medal || ""), at: Number(t.next.at) || 0, more: Number(t.next.more) || 0 } : null,
      share: t.next ? Math.max(0, Math.min(1, Number(t.next.share) || 0)) : 1,
      line: t.next ? cap(String(t.next.text || "")) + "." : GOALS_UI.words.top,
    };
  });
  const n = goals?.nearest;
  return {
    tracks,
    nearest: n && n.text ? { track: String(n.track || ""), medal: String(n.medal || ""), text: cap(String(n.text)) + "." } : null,
    medals: tracks.reduce((a, t) => a + t.medals, 0),
    max: tracks.reduce((a, t) => a + t.tiers.length, 0),
    crew: crewModel(goals?.crew),
  };
}

/**
 * The Band Crew's view model, or null when the server sends none: ``level`` of ``top``, the
 * odometer in words, ``share`` of the step to the next level, one ``line`` for what is missing, and
 * ``levels``: [{level, atText, text, state}] with the state "got", "next" or "later".
 */
export function crewModel(crew) {
  const rows = Array.isArray(crew?.levels) ? crew.levels : [];
  if (!rows.length) return null;
  const C = GOALS_UI.crew;
  const level = Math.max(0, Math.min(rows.length, Math.round(Number(crew.level) || 0)));
  const odo = Math.max(0, Number(crew.odo_m) || 0);
  const more = Math.max(0, Number(crew.more_m) || 0);
  return {
    level,
    top: rows.length,
    odo,
    odoText: fmtDistance(odo),
    share: level >= rows.length ? 1 : Math.max(0, Math.min(1, Number(crew.share) || 0)),
    line: level >= rows.length ? C.top : fill(C.more, { more: fmtDistance(more), level: level + 1 }),
    levels: rows.map((x, i) => ({
      level: i + 1,
      atText: fmtDistance(Number(x.at_m) || 0),
      text: String(x.text || ""),
      state: i < level ? "got" : i === level ? "next" : "later",
    })),
  };
}

/** The crew's new levels of a run, from its pay lines (kind "crew", no money): [{level, text}]. */
export function newCrew(pay) {
  const lines = Array.isArray(pay?.lines) ? pay.lines : [];
  return lines.filter((x) => x && x.kind === "crew").map((x) => ({ level: Math.round(Number(x.value) || 0), text: String(x.text || "") }));
}

/** The crew's badge: a stretch band between two posts in the level's colour (an SVG string). */
export function crewArt(level) {
  const C = GOALS_UI.crew.colors;
  const col = C[Math.max(0, Math.min(C.length - 1, Math.round(Number(level) || 0)))];
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 58" class="rg-medal-art" aria-hidden="true">` +
    `<circle cx="24" cy="9" r="7" fill="#ffc233" stroke="#2b211c" stroke-width="2"/>` +
    `<path d="M24 16 L36 33 L24 50" fill="none" stroke="${col}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>` +
    `<circle cx="24" cy="52" r="4" fill="#4a5568" stroke="#2b211c" stroke-width="2"/>` +
    `<text x="13" y="38" text-anchor="middle" font-family="system-ui,sans-serif" font-size="17" font-weight="800" fill="#2b211c">${Math.round(Number(level) || 0)}</text>` +
    `</svg>`
  );
}

/** From this many new medals in one run the card shows them in one compact row (the Viaduct's dive
 * gave seven, and seven rows pushed Again off a 1080 px page). */
export const MEDALS_FOLD = 3;

/**
 * The card's medals of a run: {fold, count, cents}. ``fold``: one compact row of their pictures and
 * their sum, in place of a row for each. ``got``: newMedals; ``crewUp``: the new Band Crew levels.
 */
export function cardMedalsModel(got = [], crewUp = []) {
  const count = got.length + crewUp.length;
  return { fold: count >= MEDALS_FOLD, count, cents: got.reduce((n, x) => n + (Number(x.cents) || 0), 0) };
}

/** The new medals of a run, from its pay lines (kind "medal"): [{track, tier, text, cents}]. */
export function newMedals(pay) {
  const lines = Array.isArray(pay?.lines) ? pay.lines : [];
  return lines
    .filter((x) => x && x.kind === "medal")
    .map((x) => ({ track: String(x.key || ""), tier: Math.round(Number(x.value) || 0), text: String(x.text || ""), cents: Math.round(Number(x.cents) || 0) }));
}

/** The picture of a medal: a ribbon, a disc of its metal, and the track's mark (an SVG string). */
export function medalArt(medal, track = "") {
  const [disc, lit, dark] = GOALS_UI.metals[medal] || GOALS_UI.metals.bronze;
  const ink = UI.ink;
  const markName = GOALS_UI.marks[track] || "";
  const inner = markName ? glyph(markName).replace(/^<svg[^>]*>/, "").replace(/<\/svg>$/, "") : "";
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 58" class="rg-medal-art" aria-hidden="true">` +
    `<path d="M11 2h11l5 17-9 6z" fill="#d9431f" stroke="${ink}" stroke-width="2.4" stroke-linejoin="round"/>` +
    `<path d="M37 2H26l-5 17 9 6z" fill="#2f6fd6" stroke="${ink}" stroke-width="2.4" stroke-linejoin="round"/>` +
    `<circle cx="24" cy="37" r="17" fill="${disc}" stroke="${ink}" stroke-width="2.6"/>` +
    `<circle cx="24" cy="37" r="12.2" fill="none" stroke="${dark}" stroke-width="1.8"/>` +
    `<path d="M12.5 31.5a12.5 12.5 0 0 1 8-7.2" fill="none" stroke="${lit}" stroke-width="2.6" stroke-linecap="round"/>` +
    (inner ? `<g transform="translate(15 28) scale(0.75)" fill="none" stroke="${ink}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">${inner}</g>` : "") +
    `</svg>`
  );
}

const CSS = `
.rg-goalsbtn i{flex:0 0 auto;width:8px;height:8px;border-radius:50%;background:var(--rg-gold);box-shadow:0 0 0 2px rgba(246,185,59,0.3)}
.rg-goalsbtn i[hidden]{display:none}
.rg-goalswrap{position:fixed;inset:0;z-index:60;display:flex;align-items:center;justify-content:center;background:rgba(28,20,16,0.5);pointer-events:auto;font-family:var(--rg-font)}
.rg-goalswrap[hidden]{display:none}
.rg-goals{width:min(980px,calc(100vw - 32px));max-height:calc(100vh - 80px);display:flex;flex-direction:column;border-radius:22px;overflow:hidden;background:var(--rg-chalk);
  color:var(--rg-ink);box-shadow:0 24px 60px rgba(28,20,16,0.45)}
.rg-goals-head{display:flex;align-items:center;gap:14px;padding:14px 20px;background:var(--rg-ink);color:var(--rg-chalk)}
.rg-goals-head h2{flex:1;margin:0;display:flex;align-items:center;gap:10px;font:800 20px/1.2 var(--rg-font)}
.rg-goals-head h2 .rg-ic{width:22px;height:22px}
.rg-goals-head .count{font:700 14px/1 var(--rg-font);padding:8px 12px;border-radius:999px;border:1.5px solid rgba(255,244,220,0.3);font-variant-numeric:tabular-nums}
.rg-goals-head .rg-btn{background:transparent;color:var(--rg-chalk);border:0;height:34px;min-height:0}
.rg-goals-head .rg-btn:hover{background:var(--rg-ink2)}
.rg-goals-body{overflow:auto;padding:16px 20px 20px;display:flex;flex-direction:column;gap:12px}
.rg-ladder{display:grid;grid-template-columns:minmax(200px,0.8fr) 3fr;gap:16px;align-items:center;padding:12px 14px;border-radius:18px;background:#fffaf0;border:1px solid var(--rg-line);
  box-shadow:0 1px 0 rgba(43,33,28,0.08)}
.rg-ladder.fresh{border-color:var(--rg-gold2);box-shadow:0 0 0 3px rgba(246,185,59,0.45)}
.rg-ladder-head b{display:block;font:800 17px/1.2 var(--rg-font)}
.rg-ladder-head p{margin:3px 0 8px;color:var(--rg-dim);font-size:13px}
.rg-ladder-head .best{display:inline-flex;gap:6px;align-items:baseline;padding:5px 10px;border-radius:10px;background:var(--rg-paper2);font:700 13px/1.2 var(--rg-font);font-variant-numeric:tabular-nums}
.rg-ladder-head .best em{font-style:normal;color:var(--rg-dim);font-weight:600}
.rg-ladder-head .best.now{margin-top:6px;background:transparent;box-shadow:inset 0 0 0 1.5px var(--rg-line)}
.rg-ladder-main{min-width:0}
.rg-ladder-medals{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
.rg-medal{position:relative;display:flex;flex-direction:column;align-items:center;gap:2px;padding:8px 6px 7px;border-radius:13px;background:var(--rg-paper);min-width:0;text-align:center}
.rg-medal-art{display:block;width:44px;height:53px}
.rg-medal b{font:800 13px/1.2 var(--rg-font);font-variant-numeric:tabular-nums}
.rg-medal small{font:600 11.5px/1.2 var(--rg-font);color:var(--rg-dim);font-variant-numeric:tabular-nums}
.rg-medal.got{background:rgba(63,157,98,0.13);box-shadow:inset 0 0 0 1.5px var(--rg-go)}
.rg-medal.got small{color:var(--rg-go2);display:inline-flex;align-items:center;gap:3px}
.rg-medal.got small .rg-ic{width:12px;height:12px}
.rg-medal.next{background:#fff3d6;box-shadow:inset 0 0 0 1.5px rgba(246,185,59,0.75)}
.rg-medal.next .rg-medal-art{filter:grayscale(0.7);opacity:0.75}
.rg-medal.later{background:transparent;box-shadow:inset 0 0 0 1.5px rgba(43,33,28,0.1)}
.rg-medal.later .rg-medal-art{filter:brightness(0);opacity:0.6}
.rg-medal.later b,.rg-medal.later small{opacity:0.6}
.rg-ladder-bar{margin-top:9px;display:flex;align-items:center;gap:10px;font:600 12.5px/1.3 var(--rg-font);color:var(--rg-dim)}
.rg-ladder-bar .track{flex:0 0 34%;height:6px;border-radius:3px;background:rgba(43,33,28,0.1);overflow:hidden}
.rg-ladder-bar .track i{display:block;height:100%;background:var(--rg-gold);border-radius:3px}
.rg-ladder-bar.done{color:var(--rg-go2);font-weight:700}
/* The strip of the Stages list: the top medal of each track */
.rg-medalstrip{display:flex;align-items:center;gap:8px;width:100%;min-height:46px;padding:5px 10px;border-radius:12px;border:1px solid var(--rg-line);background:var(--rg-paper);
  color:var(--rg-ink);font:700 13px/1.2 var(--rg-font);cursor:pointer;text-align:left}
.rg-medalstrip:hover{background:var(--rg-paper2)}
.rg-medalstrip span{flex:1;min-width:0}
.rg-medalstrip span small{display:block;font:600 11.5px/1.2 var(--rg-font);color:var(--rg-dim);font-variant-numeric:tabular-nums}
.rg-medalstrip .m{flex:0 0 auto;width:26px;height:32px}
.rg-medalstrip .m .rg-medal-art{width:26px;height:32px}
.rg-medalstrip .m.none .rg-medal-art{filter:brightness(0);opacity:0.28}
/* The run card: the new medals of the run, and the line of the nearest next medal */
.rg-card-medals{display:flex;flex-direction:column;gap:5px;margin:0 0 10px}
.rg-card-medals[hidden],.rg-card-goal[hidden]{display:none}
.rg-card-medal{display:flex;align-items:center;gap:9px;padding:5px 10px 5px 7px;border-radius:12px;background:#fff3d6;box-shadow:inset 0 0 0 1.5px rgba(246,185,59,0.75);
  animation:rg-medal-in 0.32s ease-out both}
.rg-card-medal .art{flex:0 0 auto;width:26px;height:32px}
.rg-card-medal .art .rg-medal-art{width:26px;height:32px}
.rg-card-medal b{flex:1;min-width:0;font:800 14px/1.2 var(--rg-font);color:var(--rg-ink)}
.rg-card-medal .pay{font:800 14px/1 var(--rg-font);color:var(--rg-ink);font-variant-numeric:tabular-nums}
.rg-card-goal{margin:0 0 12px;padding:0 2px;color:var(--rg-dim);font:600 13px/1.35 var(--rg-font)}
.rg-card-medal.crew{background:#eef6ff;box-shadow:inset 0 0 0 1.5px rgba(74,144,217,0.6)}
.rg-card-medal.fold .arts{flex:0 0 auto;display:flex;align-items:center}
.rg-card-medal.fold .arts .art{width:22px;height:27px;margin-right:-5px}
.rg-card-medal.fold .arts .art:last-child{margin-right:2px}
.rg-card-medal.fold .arts .rg-medal-art{width:22px;height:27px}
.rg-ladder.crew .rg-ladder-medals{grid-template-columns:repeat(3,1fr)}
@keyframes rg-medal-in{from{opacity:0;transform:scale(0.9)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion: reduce){.rg-card-medal{animation:none}}
@media (max-width: 820px){.rg-ladder{grid-template-columns:1fr}}
`;

/**
 * The goals' controls: ``button`` (the bar), ``strip`` (the Stages list) and the page.
 * ``update(model, fresh)`` draws the content; ``fresh`` is the list of the tracks with a new medal
 * (the button shows a dot until the page opens). ``open()`` and ``close()`` show and hide the page.
 */
export function createGoals(doc) {
  const style = doc.createElement("style");
  style.textContent = CSS;
  doc.head.appendChild(style);
  const el = (tag, cls, text) => {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  const mark = (name) => {
    const h = el("span");
    h.innerHTML = glyph(name);
    return h.firstChild;
  };
  const medal = (m, track, cls) => {
    const d = el("div", cls);
    d.innerHTML = medalArt(m, track);
    return d;
  };
  const W = GOALS_UI.words;
  const button = el("button", "rg-btn rg-goalsbtn");
  button.type = "button";
  button.id = "btn-range-goals";
  button.style.pointerEvents = "auto";
  button.append(mark("medal"), GOALS_UI.title);
  const dot = el("i");
  dot.hidden = true;
  button.appendChild(dot);
  const strip = el("button", "rg-medalstrip");
  strip.type = "button";
  strip.id = "btn-range-medals";
  strip.title = W.open;
  const wrap = el("div", "rg-goalswrap");
  wrap.hidden = true;
  wrap.id = "range-goals";
  wrap.setAttribute("role", "dialog");
  wrap.setAttribute("aria-label", GOALS_UI.title);
  const panel = el("div", "rg-goals");
  const head = el("div", "rg-goals-head");
  const title = el("h2");
  title.append(mark("medal"), GOALS_UI.title);
  const count = el("div", "count", "0 / 16");
  count.id = "range-goals-count";
  const close = el("button", "rg-btn", "Close");
  close.type = "button";
  close.id = "btn-goals-close";
  close.appendChild(el("kbd", "", "Esc"));
  head.append(title, count, close);
  const body = el("div", "rg-goals-body");
  panel.append(head, body);
  wrap.appendChild(panel);

  let model = null;
  let drawn = "";
  let fresh = new Set();
  const api = {
    button,
    strip,
    el: wrap,
    get isOpen() {
      return !wrap.hidden;
    },
    get model() {
      return model;
    },
    get fresh() {
      return [...fresh];
    },
    open() {
      wrap.hidden = false;
      drawn = "";
      draw();
    },
    close() {
      wrap.hidden = true;
      // He saw the new medals: the dot and the marks go
      fresh = new Set();
      dot.hidden = true;
      drawn = "";
    },
    /** ``add``: the tracks with a new medal from the last run. */
    update(m, add = null) {
      model = m;
      for (const k of add || []) fresh.add(k);
      dot.hidden = fresh.size === 0;
      draw();
    },
  };
  button.addEventListener("click", () => (api.isOpen ? api.close() : api.open()));
  strip.addEventListener("click", () => api.open());
  close.addEventListener("click", () => api.close());
  wrap.addEventListener("pointerdown", (ev) => {
    if (ev.target === wrap) api.close();
  });

  function draw() {
    if (!model) return;
    const cw = model.crew;
    const key = JSON.stringify([model.tracks.map((t) => [t.key, t.medals, t.bestText, t.share, t.now]), [...fresh], !wrap.hidden, cw ? [cw.level, cw.odoText] : null]);
    if (key === drawn) return;
    drawn = key;
    // The strip: the top medal of each track, or an empty place
    strip.textContent = "";
    const txt = el("span", "", W.medals);
    txt.appendChild(el("small", "", `${model.medals} / ${model.max}`));
    strip.appendChild(txt);
    for (const t of model.tracks) {
      const m = medal(t.top || "bronze", t.key, `m${t.top ? "" : " none"}`);
      m.dataset.track = t.key;
      m.dataset.medal = t.top;
      m.title = t.top ? t.tiers[t.medals - 1].name : t.name;
      strip.appendChild(m);
    }
    count.textContent = `${model.medals} / ${model.max}`;
    if (wrap.hidden) return;
    const top = body.scrollTop;
    body.textContent = "";
    for (const t of model.tracks) {
      const row = el("div", `rg-ladder${fresh.has(t.key) ? " fresh" : ""}`);
      row.dataset.track = t.key;
      const hd = el("div", "rg-ladder-head");
      hd.append(el("b", "", t.name), el("p", "", t.text));
      const best = el("span", "best");
      best.append(el("em", "", W.best), t.bestText);
      hd.appendChild(best);
      if (t.streak && t.best > 0) {
        const now = el("span", "best now");
        now.append(el("em", "", W.now), goalValue(t, t.now));
        hd.appendChild(now);
      }
      const main = el("div", "rg-ladder-main");
      const medals = el("div", "rg-ladder-medals");
      for (const x of t.tiers) {
        const m = medal(x.medal, t.key, `rg-medal ${x.state}`);
        m.dataset.tier = String(x.tier);
        m.dataset.state = x.state;
        m.title = x.name;
        m.appendChild(el("b", "", x.atText));
        const pay = el("small");
        if (x.state === "got") pay.append(mark("check"), dollars(x.dollars * 100));
        else pay.textContent = fill(W.pays, { price: dollars(x.dollars * 100) });
        m.appendChild(pay);
        medals.appendChild(m);
      }
      const bar = el("div", `rg-ladder-bar${t.next ? "" : " done"}`);
      if (t.next) {
        const track = el("div", "track");
        const f = el("i");
        f.style.width = `${Math.round(100 * t.share)}%`;
        track.appendChild(f);
        bar.append(track, t.line);
      } else bar.textContent = t.line;
      main.append(medals, bar);
      row.append(hd, main);
      body.appendChild(row);
    }
    if (cw) {
      // The Band Crew: the odometer and the crew's levels (no money)
      const C = GOALS_UI.crew;
      const row = el("div", `rg-ladder crew${fresh.has("crew") ? " fresh" : ""}`);
      row.dataset.track = "crew";
      const hd = el("div", "rg-ladder-head");
      hd.append(el("b", "", C.name), el("p", "", C.text));
      const odo = el("span", "best");
      odo.append(el("em", "", C.odo), cw.odoText);
      hd.appendChild(odo);
      const main = el("div", "rg-ladder-main");
      const steps = el("div", "rg-ladder-medals");
      for (const x of cw.levels) {
        const m = el("div", `rg-medal ${x.state}`);
        m.innerHTML = crewArt(x.level);
        m.dataset.tier = String(x.level);
        m.dataset.state = x.state;
        m.title = x.text;
        m.appendChild(el("b", "", x.atText));
        const sm = el("small");
        if (x.state === "got") sm.append(mark("check"), fill(C.step, { level: x.level }));
        else sm.textContent = fill(C.step, { level: x.level });
        m.appendChild(sm);
        steps.appendChild(m);
      }
      const bar = el("div", `rg-ladder-bar${cw.level < cw.top ? "" : " done"}`);
      if (cw.level < cw.top) {
        const track = el("div", "track");
        const f = el("i");
        f.style.width = `${Math.round(100 * cw.share)}%`;
        track.appendChild(f);
        bar.append(track, cw.line);
      } else bar.textContent = cw.line;
      main.append(steps, bar);
      row.append(hd, main);
      body.appendChild(row);
    }
    body.scrollTop = top;
  }

  return api;
}
