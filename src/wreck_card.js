/**
 * The run card's wreck part (a wrecking course, server/wreck.py report in SCENE.range.last_run.wreck).
 * It reads at one look:
 *
 * - one bar: the share of the yard that he wrecked, with a mark at the share that clears it;
 * - one chip for each material: how many blocks broke and how many fell;
 * - the chain, when one structure set off the next: "Short tower → Glass house", and its extra pay;
 * - the combo, when Boop hit more than one structure himself, and its extra pay.
 *
 * The card is the only place for these facts: nothing is written over the play space.
 *
 * On his track (the report has ``track``) there is no yard to clear: the head says what the smash
 * paid, and the chips, the chain and the combo are the same.
 */

const STYLE_ID = "wreck-card-style";
const CSS = `
.wk-card{margin:0 0 12px;display:flex;flex-direction:column;gap:8px}
.wk-bar{position:relative;height:14px;border-radius:7px;background:var(--rg-paper2,#efe9df);overflow:visible}
.wk-bar i{position:absolute;left:0;top:0;bottom:0;border-radius:7px;background:#e0703c}
.wk-bar[data-clear="1"] i{background:var(--rg-go,#3aa65b)}
.wk-bar b{position:absolute;top:-3px;bottom:-3px;width:3px;margin-left:-1.5px;border-radius:2px;background:var(--rg-ink,#2a2420)}
.wk-head{display:flex;justify-content:space-between;font:700 13px/1.2 var(--rg-font);color:var(--rg-ink,#2a2420)}
.wk-head span{color:var(--rg-dim,#7a6f63);font-weight:600}
.wk-mats{display:flex;flex-wrap:wrap;gap:6px}
.wk-chip{display:inline-flex;align-items:center;gap:6px;padding:4px 8px;border-radius:9px;background:var(--rg-paper2,#efe9df);font:600 12px/1.2 var(--rg-font);color:var(--rg-ink,#2a2420)}
.wk-chip i{width:10px;height:10px;border-radius:3px;box-shadow:inset 0 0 0 1px rgba(0,0,0,0.25)}
.wk-row{display:flex;align-items:center;gap:8px;padding:6px 10px;border-radius:10px;background:#fff4e0;font:700 13px/1.3 var(--rg-font);color:var(--rg-ink,#2a2420)}
.wk-row .wk-what{flex:1 1 auto;min-width:0}
.wk-row .wk-what span{font-weight:600;color:var(--rg-dim,#7a6f63)}
.wk-row .wk-pay{flex:0 0 auto;font-variant-numeric:tabular-nums;color:var(--rg-go2,#2b7f45)}
`;

const SWATCH = Object.freeze({
  glass: "#9cd6ec",
  brick: "#b55841",
  wood: "#a8743f",
  crate: "#d9b27a",
  barrel: "#d9483b",
  stone: "#9a968c",
});
const MAT_NAME = Object.freeze({ glass: "Glass", brick: "Brick", wood: "Wood", crate: "Crates", barrel: "Barrels", stone: "Stone" });

function pct(x) {
  return Math.round(100 * Math.max(0, Math.min(1, Number(x) || 0)));
}

/** The pay of one kind of line, in cents (the money that the wallet got). */
function lineCents(run, kind) {
  let c = 0;
  for (const l of run?.pay?.lines || []) if (l.kind === kind) c += Math.round(Number(l.cents) || 0);
  return c;
}

/**
 * The model of the wreck part, or null when the run is not on a wrecking course.
 * @param {any} run  SCENE.range.last_run
 */
export function wreckCardModel(run) {
  const w = run?.wreck;
  if (!w || typeof w !== "object") return null;
  const share = Number(w.share) || 0;
  const clear = Number(w.clear_share) || 0;
  const mats = (Array.isArray(w.mats) ? w.mats : [])
    .filter((m) => SWATCH[m.mat] && (m.broke > 0 || m.fell > 0))
    .map((m) => {
      const parts = [];
      if (m.broke > 0) parts.push(`${m.broke} broke`);
      if (m.fell > 0) parts.push(`${m.fell} fell`);
      return { mat: m.mat, color: SWATCH[m.mat], text: `${MAT_NAME[m.mat]}: ${parts.join(", ")}` };
    });
  const chain = Array.isArray(w.chain) && w.chain.length >= 2 ? w.chain.map(String) : null;
  const hits = Number(w.boop_hits) || 0;
  const track = Boolean(w.track);
  return {
    track,
    cents: lineCents(run, "wreck"),
    share,
    clear,
    cleared: share >= clear && clear > 0,
    shareText: track ? (share > 0 ? "Smashed" : "Nothing smashed") : `Wrecked ${pct(share)}%`,
    clearText: `clear ${pct(clear)}%`,
    mats,
    chain: chain ? { text: chain.join(" → "), links: chain.length - 1, cents: lineCents(run, "chain") } : null,
    combo: hits >= 2 ? { text: `Boop hit ${hits} structures`, cents: lineCents(run, "combo") } : null,
    empty: share <= 0,
  };
}

/** The card's top line for a wrecking course (null: the card keeps its own line). */
export function wreckLine(run, tone) {
  const m = wreckCardModel(run);
  if (!m || m.track) return null; // (his track: the card keeps its distance line)
  if (tone === "ko" || tone === "pop") return null; // the hurt line stays: he paid for the wreck with it
  const chain = m.chain ? ` The ${m.chain.text.split(" → ")[0].toLowerCase()} took ${m.chain.links === 1 ? "the next one" : `${m.chain.links} more`} down.` : "";
  if (m.cleared) return `Cleared! Boop wrecked ${pct(m.share)}% of the yard.${chain}`;
  if (m.empty) return "Nothing broke. Hit a structure to wreck it.";
  return `Wrecked ${pct(m.share)}%. The yard needs ${pct(m.clear)}%.${chain}`;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function ensureStyle() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const st = document.createElement("style");
  st.id = STYLE_ID;
  st.textContent = CSS;
  document.head.appendChild(st);
}

/** The DOM part of the card. ``render(run, dollars)`` fills it, or hides it on another course. */
export function createWreckCard() {
  ensureStyle();
  const root = el("div", "wk-card");
  root.id = "range-card-wreck";
  root.hidden = true;
  let key = "";
  return {
    el: root,
    render(run, dollars) {
      const m = wreckCardModel(run);
      const k = m ? JSON.stringify([run?.id, m.share, m.mats.length, m.chain?.cents, m.combo?.cents, m.cents]) : "";
      if (k === key) return;
      key = k;
      root.textContent = "";
      root.hidden = !m;
      if (!m) return;
      const head = el("div", "wk-head");
      if (m.track) {
        // His track: what the smash paid (the chain and the combo have their own rows)
        head.append(el("b", "", m.shareText), el("span", "", m.cents > 0 ? `+${dollars(m.cents)}` : ""));
        root.append(head);
      } else {
        head.append(el("b", "", m.shareText), el("span", "", m.clearText));
        const bar = el("div", "wk-bar");
        bar.dataset.clear = m.cleared ? "1" : "";
        const fill = el("i");
        fill.style.width = `${pct(m.share)}%`;
        const mark = el("b");
        mark.style.left = `${pct(m.clear)}%`;
        bar.append(fill, mark);
        root.append(head, bar);
      }
      if (m.mats.length) {
        const mats = el("div", "wk-mats");
        for (const c of m.mats) {
          const chip = el("span", "wk-chip");
          const sw = el("i");
          sw.style.background = c.color;
          chip.append(sw, c.text);
          mats.appendChild(chip);
        }
        root.appendChild(mats);
      }
      for (const [word, r] of [["Chain", m.chain], ["Combo", m.combo]]) {
        if (!r) continue;
        const row = el("div", "wk-row");
        row.dataset.kind = word.toLowerCase();
        const what = el("div", "wk-what");
        what.append(`${word}: `, el("span", "", r.text));
        row.append(what, el("div", "wk-pay", r.cents > 0 ? `+${dollars(r.cents)}` : ""));
        root.appendChild(row);
      }
    },
  };
}

/**
 * The places that paid on a wrecking course, in the world: ``hit`` is the structure that Boop hit
 * with the most pay, ``goal`` the last structure of the chain (or the one that paid most).
 */
export function wreckPlaces(run) {
  const w = run?.wreck;
  const rows = Array.isArray(w?.structs) ? w.structs : [];
  if (!rows.length) return null;
  const paid = rows.filter((r) => Number(r.pay) > 0);
  if (!paid.length) return null;
  const best = (list) => list.reduce((a, b) => (Number(b.pay) > Number(a.pay) ? b : a), list[0]);
  const hitRows = paid.filter((r) => r.hit);
  const hit = best(hitRows.length ? hitRows : paid);
  const keys = Array.isArray(w.chain_keys) ? w.chain_keys : [];
  const end = keys.length >= 2 ? rows[keys[keys.length - 1]] : best(paid);
  return { hit: [Number(hit.x), Number(hit.y)], goal: end ? [Number(end.x), Number(end.y)] : [Number(hit.x), Number(hit.y)] };
}
