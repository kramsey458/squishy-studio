/**
 * The Range's shop (docs/RANGE.md section 7), 2026-12-08. The owner: "i want a separate shop/item
 * menu instead of just havign 2 things popup ater every level".
 *
 * One screen that the player opens himself: the "Shop" button in the top bar, or the offer on the run
 * card (it names the buy that answers the last run, or the cheapest). All items in view by class
 * (SHOP.classes: launchers, body gear, flight gear), each with its tiers, the price, what it changes
 * in plain words, owned and worn, and the locked ones with what opens them. Buy and wear there: a buy
 * wears the new tier (``range_buy``), and an owned tier can be worn again (``range_equip``; gear's
 * "None" takes it off). A launcher that the stage lets him pick has "Use" (``range_level``).
 *
 * The prices, the values and the ladders come from the server (SCENE.range.wallet.kit: one home,
 * server/range_progress.py KIT). The layout is data (SHOP): the classes, their order, their rows and
 * the words. shopModel is plain logic (node tests: tests/e2e/test_range_logic.mjs); createShop draws it.
 *
 * The screen's look (2026-12-08) is the Range's family (client/src/range_look/ui_css.js): an ink head
 * with the bar's money pill, chalk paper, and one picture for each tier of each item, drawn in code
 * (client/src/range_look/ui_icons.js itemArt). A rail at the left names the classes and jumps to
 * one, so the screen still works with many more items. Each tier's row says its state with a shape
 * as well as a colour: worn (a green tick), owned (a "Wear" button), can buy (a gold button), not
 * the money yet (a faint button, what is missing and a bar of how far he is), locked (a lock).
 */

import { buyLine, dollars } from "./range_logic.js";
import { glyph, itemArt } from "./range_look/ui_icons.js";

/** The layout. Change these, not the code. A kit row of a kind with no class does not show. */
export const SHOP = Object.freeze({
  title: "Shop",
  classes: Object.freeze([
    Object.freeze({ key: "launchers", title: "Launchers", kinds: Object.freeze(["launcher"]), order: Object.freeze(["sling", "cannon"]) }),
    Object.freeze({ key: "body", title: "Body gear", kinds: Object.freeze(["gear"]), order: Object.freeze(["helmet", "chestpad", "kneepads"]) }),
    Object.freeze({ key: "flight", title: "Flight gear", kinds: Object.freeze(["flight"]), order: Object.freeze(["glide", "sling_long"]), empty: "Nothing here yet." }),
  ]),
  // Flight gear data (server/range_flight.py GLIDE_TIERS & SLING_LONG): included free on Brick Viaduct & Open Field
  flight: Object.freeze([
    Object.freeze({
      key: "glide",
      name: "Glide Suit",
      kind: "flight",
      wear_min: 0,
      text: "Hold in flight to spread your wings, ride updraft fans, and flare before landing.",
      tiers: Object.freeze([
        Object.freeze({ level: 0, name: "Bare", value: 0.14, price: null, line: "Spread arms and legs for basic glide and flare." }),
        Object.freeze({ level: 1, name: "Paper Wings", value: 0.28, price: null, line: "Broader paper foil: twice the wing area for steadier glides." }),
        Object.freeze({ level: 2, name: "Stunt Glider", value: 0.42, price: null, line: "Full cambered wing: 3x area for long swoops and fan climbs." }),
      ]),
    }),
    Object.freeze({
      key: "sling_long",
      name: "Long Band",
      kind: "flight",
      wear_min: 0,
      text: "Extra-long Sling draw band tuned for tall Brick Viaduct and Open Field arcs.",
      tiers: Object.freeze([
        Object.freeze({ level: 0, name: "Standard Sling", value: 26.0, price: null, line: "Short-stage Sling bands (up to 26 m/s)." }),
        Object.freeze({ level: 1, name: "Long Band", value: 32.6, price: null, line: "33 m/s at a full pull over a 1.02 m draw stroke." }),
      ]),
    }),
  ]),
  // The words (plain). {name} a tier's name, {stage} a stage's number, {price} a price
  words: Object.freeze({
    none: "None",
    noneLine: "Nothing on: no protection.",
    // A tier that he has: gear is worn, a launcher's tier is fitted
    on: Object.freeze({ gear: "Worn", launcher: "Fitted", flight: "Worn" }),
    put: Object.freeze({ gear: "Wear", launcher: "Fit", flight: "Wear" }),
    inUse: "In use",
    use: "Use",
    buy: "Buy",
    free: "Free",
    locked: "Locked",
    freeLoadout: "Free loadout",
    longCourses: "Long courses",
    longCourseOnly: "Included free on Brick Viaduct & Open Field.",
    freeAt: "Free when you clear stage {stage}.",
    after: "After {name}.",
    short: "{price} more",
    pickFrom: "You can pick it from stage {stage}.",
    pickAtStart: "Pick it before a launch: Again, then Use.",
    offerOk: "You can buy it",
    offerShort: "{price} more to go",
    allBought: "All the kit is yours",
  }),
});

const fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (_m, k) => (v[k] != null ? String(v[k]) : ""));
const cents = (dollarsIn) => Math.round((Number(dollarsIn) || 0) * 100);

/** A tier's plain line: a launcher's top speed (and how much faster than the tier under it), gear's toughness. */
export function tierLine(row, tier, prev) {
  if (tier?.line) return String(tier.line);
  const v = Number(tier?.value) || 0;
  if (row.kind !== "launcher") return v <= 1 ? SHOP.words.noneLine : buyLine({ kind: "gear", key: row.key, now_v: 1, next_v: v });
  const top = `${Math.round(v)} m/s at a full pull`;
  const pv = Number(prev?.value) || 0;
  return pv > 0 ? `${top}: ${Math.round(100 * (v / pv - 1))}% faster than the ${prev.name || "last"}.` : `${top}.`;
}

/**
 * The shop's content. ``wallet``: SCENE.range.wallet; ``launcher``: the launcher of the stage now;
 * ``levelIdx``: the stage (0-based); ``phase``: the Range's phase; ``moneyCents``: the wallet's money;
 * ``freeKit``: true on free-loadout long courses (Viaduct, Open Field); ``kit`` / ``glide``: live
 * free-course loadout tiers; ``flight``: optional flight-gear item rows (from ``SHOP.flight``).
 * Returns {money, freeLoadout, classes: [{key, title, empty, items}], offer (the card's), offers (the wallet's next buys), canBuy}. An item: {key, name, text,
 * kind, owned, worn, have (he has a tier of it), locked, lock (what opens it), inUse, canUse, useNote,
 * tiers}. A tier: {level, name, line, price, state, short, after}; its state is "on" (worn or fitted),
 * "owned" (put it on), "buy", "short" (not the money yet), "free" (it comes with a clear) or "later"
 * (after the tier before it). Gear's "None" (take it off) shows only when he has a tier of it.
 */
export function shopModel({ wallet, launcher = "sling", levelIdx = 0, phase = "room", moneyCents = 0, freeKit = false, kit = null, glide = 0, flight = null }) {
  const money = Math.max(0, Math.round(Number(moneyCents) || 0));
  const baseRows = Array.isArray(wallet?.kit) ? wallet.kit : [];
  const extraFlight = Array.isArray(flight) ? flight : [];
  const rows = extraFlight.length
    ? [...baseRows, ...extraFlight.filter((f) => !baseRows.some((r) => r.key === f.key))]
    : baseRows;
  const pickFrom = Number(wallet?.launcher_pick_from) || 3;
  const stageNo = (Number(levelIdx) || 0) + 1;
  const W = SHOP.words;
  let canBuy = 0;
  const freeWorn = (row, maxLv) => {
    if (row.key === "glide") return Math.max(0, Math.min(maxLv, Math.round(Number(glide) || 0)));
    if (row.key === "sling_long") return Number(kit?.sling_level) >= 3 ? 1 : 0;
    const t = kit?.tiers?.[row.key];
    if (t != null && Number.isFinite(Number(t))) return Math.max(0, Math.min(maxLv, Math.round(Number(t))));
    return maxLv;
  };
  const item = (row) => {
    const isLauncher = row.kind === "launcher";
    const isFlight = row.kind === "flight";
    const tiers = Array.isArray(row.tiers) ? row.tiers : [];
    const maxLv = tiers.reduce((m, t) => Math.max(m, Number(t.level) || 0), 0);
    const wearMin = Math.max(0, Number(row.wear_min) || 0);
    const owned = freeKit ? maxLv : isFlight ? 0 : Math.max(0, Number(row.level) || 0);
    const worn = freeKit ? Math.max(wearMin, freeWorn(row, maxLv)) : isFlight ? -1 : Number.isFinite(Number(row.worn)) ? Number(row.worn) : owned;
    // A launcher is his from its first real tier (the cannon comes with a clear); gear from tier 1; flight gear on long courses
    const have = freeKit
      ? true
      : isFlight
        ? false
        : isLauncher
          ? owned >= wearMin && (Number(tiers.find((t) => Number(t.level) === owned)?.value) || 0) > 0
          : owned >= 1;
    const out = [];
    for (const t of tiers) {
      const lv = Number(t.level);
      if (lv < wearMin || (!isLauncher && !isFlight && lv === 0 && !have)) continue;
      const prev = out.length ? out[out.length - 1] : null;
      const price = freeKit || t.price == null ? null : Number(t.price);
      let state;
      if (isFlight && !freeKit) state = "free";
      else if (lv <= owned && (have || lv === 0)) state = lv === worn ? "on" : "owned";
      else if (lv === owned + 1 || (isLauncher && !have && lv === wearMin)) {
        if (price == null) state = "free";
        else state = money >= cents(price) ? "buy" : "short";
      } else state = "later";
      if (state === "buy") canBuy += 1;
      out.push({
        level: lv,
        name: lv === 0 && !isLauncher && !isFlight ? W.none : t.name || row.name,
        line: tierLine(row, t, isLauncher ? prev : null),
        value: Number(t.value) || 0,
        price,
        state,
        freeAt: t.free_at ?? null,
        short: state === "short" ? cents(price) - money : 0,
        after: state === "later" && prev ? prev.name : "",
      });
    }
    const free = out.find((t) => t.state === "free");
    const locked = (isLauncher && !have) || (isFlight && !freeKit);
    const inUse = isLauncher && have && row.key === launcher;
    const pickOpen = freeKit || stageNo >= pickFrom;
    let useNote = "";
    if (isLauncher && have && !inUse) useNote = !pickOpen ? fill(W.pickFrom, { stage: pickFrom }) : phase !== "room" ? W.pickAtStart : "";
    return {
      key: row.key,
      name: row.name,
      text: row.text || "",
      kind: row.kind,
      owned,
      worn,
      have,
      locked,
      lockBadge: isFlight && !freeKit ? W.longCourses : null,
      lock: locked ? (isFlight && !freeKit ? W.longCourseOnly : free?.freeAt ? fill(W.freeAt, { stage: free.freeAt }) : W.locked) : null,
      inUse,
      canUse: isLauncher && have && !inUse && pickOpen && phase === "room",
      useNote,
      tiers: out,
    };
  };
  const classes = SHOP.classes.map((c) => {
    const rank = (k) => {
      const i = c.order.indexOf(k);
      return i < 0 ? c.order.length : i;
    };
    const mine = rows.filter((r) => c.kinds.includes(r.kind)).sort((a, b) => rank(a.key) - rank(b.key));
    return { key: c.key, title: c.title, empty: c.empty || "", items: mine.map(item) };
  });
  // The wallet's next buys (the answer to the last run first, then the cheapest): the card offers the first
  const offers = freeKit
    ? []
    : (Array.isArray(wallet?.next) ? wallet.next : []).map((nx) => ({
        key: nx.key,
        label: String(nx.tier || nx.name || ""),
        price: Number(nx.price) || 0,
        ok: money >= cents(nx.price),
        short: Math.max(0, cents(nx.price) - money),
      }));
  return { money, freeLoadout: Boolean(freeKit), classes, offer: offers[0] || null, offers, canBuy };
}

const CSS = `
.rg-shopwrap{position:fixed;inset:0;z-index:30;background:rgba(27,18,12,0.58);display:flex;align-items:flex-start;justify-content:center;
  padding:60px 24px 24px;box-sizing:border-box;font-family:var(--rg-font)}
.rg-shopwrap[hidden]{display:none}
.rg-shop{width:min(1120px,100%);max-height:calc(100vh - 84px);display:flex;flex-direction:column;border-radius:22px;background:var(--rg-paper);
  box-shadow:var(--rg-shadow);color:var(--rg-ink);font:500 14px/1.35 var(--rg-font);overflow:hidden}
.rg-shop-head{display:flex;align-items:center;gap:12px;padding:12px 14px 12px 20px;background:var(--rg-ink);color:var(--rg-chalk)}
.rg-shop-head h2{margin:0;flex:1;display:flex;align-items:center;gap:10px;font:800 20px/1.2 var(--rg-font)}
.rg-shop-head h2 .rg-ic{width:22px;height:22px}
.rg-shop-money.free::before{display:none}
.rg-shop-money.free{padding-left:13px;border-color:rgba(255,244,220,0.3);font-size:13.5px}
.rg-shop-head .rg-btn{background:transparent;color:var(--rg-chalk);border:0;height:34px;min-height:0}
.rg-shop-head .rg-btn:hover{background:var(--rg-ink2)}
.rg-shop-main{display:flex;flex:1;min-height:0}
.rg-shop-rail{flex:0 0 184px;display:flex;flex-direction:column;gap:4px;padding:14px 10px;background:var(--rg-paper2);border-right:1px solid var(--rg-line);overflow:auto}
.rg-rail{display:flex;align-items:center;gap:8px;width:100%;height:42px;padding:0 10px 0 12px;border:0;border-radius:11px;background:transparent;color:var(--rg-ink);
  font:700 14px/1.2 var(--rg-font);text-align:left;cursor:pointer;transition:background-color .12s ease}
.rg-rail:hover{background:var(--rg-paper3)}
.rg-rail.on{background:var(--rg-ink);color:var(--rg-chalk)}
.rg-rail span{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rg-rail small{font:700 12px/1 var(--rg-font);opacity:0.6;font-variant-numeric:tabular-nums}
.rg-rail i,.rg-shopbtn i,.rg-shopoffer i{flex:0 0 auto;width:8px;height:8px;border-radius:50%;background:var(--rg-gold);box-shadow:0 0 0 2px rgba(246,185,59,0.3)}
.rg-rail i[hidden],.rg-shopbtn i[hidden]{display:none}
.rg-shop-body{flex:1;min-width:0;overflow:auto;padding:2px 20px 22px;scroll-behavior:smooth}
.rg-shop-class h3{margin:18px 2px 10px;font:800 12px/1.2 var(--rg-font);letter-spacing:.09em;text-transform:uppercase;color:var(--rg-dim)}
.rg-shop-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:14px;align-items:start}
.rg-shop-empty{padding:14px 16px;border-radius:14px;border:1.5px dashed rgba(43,33,28,0.24);color:var(--rg-dim)}
.rg-item{border-radius:18px;background:#fffaf0;border:1px solid var(--rg-line);padding:12px;display:flex;flex-direction:column;gap:10px;
  box-shadow:0 1px 0 rgba(43,33,28,0.08);transition:box-shadow .2s ease,border-color .2s ease}
.rg-item.focus{border-color:var(--rg-gold2);box-shadow:0 0 0 3px rgba(246,185,59,0.45)}
.rg-item.locked{background:var(--rg-paper)}
.rg-item-head{display:grid;grid-template-columns:78px 1fr;gap:12px;align-items:center}
.rg-plate{width:78px;height:78px;border-radius:16px;background:radial-gradient(circle at 50% 38%,#fff8e6 0,var(--rg-paper2) 78%);border:1px solid var(--rg-line);
  display:flex;align-items:center;justify-content:center}
.rg-art{display:block;width:100%;height:100%}
.rg-plate .rg-art{width:86%;height:86%}
.rg-item.locked .rg-plate .rg-art,.rg-tier.later .rg-tier-art .rg-art{filter:grayscale(0.85);opacity:0.5}
.rg-item-title{display:flex;align-items:center;gap:8px;margin:0 0 3px}
.rg-item-title b{font:800 17px/1.2 var(--rg-font);flex:1;min-width:0}
.rg-badge{display:inline-flex;align-items:center;gap:5px;font:700 12px/1 var(--rg-font);padding:5px 9px;border-radius:999px;background:var(--rg-paper2);color:var(--rg-dim);white-space:nowrap}
.rg-badge .rg-ic{width:12px;height:12px}
.rg-badge.use{background:var(--rg-ink);color:var(--rg-chalk)}
.rg-badge.lock{background:var(--rg-paper3);color:var(--rg-ink)}
.rg-item-title .rg-btn{min-height:30px;padding:0 12px;font-size:13px}
.rg-item p{margin:0;color:var(--rg-dim);font-size:13px}
.rg-item p.why{color:var(--rg-ink);font-weight:700;display:flex;align-items:center;gap:6px;padding:7px 10px;border-radius:10px;background:var(--rg-paper2)}
.rg-item p.why .rg-ic{width:14px;height:14px}
.rg-tiers{display:flex;flex-direction:column;gap:5px}
.rg-tier{position:relative;display:grid;grid-template-columns:40px 1fr auto;align-items:center;gap:10px;padding:6px 10px 6px 6px;border-radius:13px;background:var(--rg-paper);overflow:hidden}
.rg-tier-art{width:40px;height:40px;border-radius:10px;background:var(--rg-paper2);display:flex;align-items:center;justify-content:center}
.rg-tier-art .rg-art{width:90%;height:90%}
.rg-tier.on{background:rgba(63,157,98,0.15);box-shadow:inset 0 0 0 1.5px var(--rg-go)}
.rg-tier.on .rg-tier-art{background:#fffaf0}
.rg-tier.later .rg-tier-text{opacity:0.62}
.rg-tier-text{min-width:0}
.rg-tier-text b{display:block;font:700 14px/1.25 var(--rg-font)}
.rg-tier-text small{display:block;color:var(--rg-dim);font-size:12px;line-height:1.3}
.rg-tier .act{flex:0 0 auto;min-width:84px;display:flex;flex-direction:column;align-items:flex-end;gap:3px;font:700 13px/1.2 var(--rg-font);white-space:nowrap;font-variant-numeric:tabular-nums}
.rg-tier .act .rg-btn{min-height:32px;padding:0 12px;font-size:13px;border-radius:10px}
.rg-tier .act .rg-btn.primary::before{content:"";width:13px;height:13px;border-radius:50%;background:#ffe7a3;box-shadow:inset 0 0 0 2px var(--rg-gold2)}
.rg-tier .act .rg-btn:disabled{opacity:1;background:var(--rg-paper2);border-color:transparent;color:var(--rg-dim)}
.rg-tier .act small{font:700 11.5px/1 var(--rg-font);color:var(--rg-dim)}
.rg-tier .act.on{flex-direction:row;align-items:center;gap:5px;color:var(--rg-go2)}
.rg-tier .act.on .rg-ic{width:16px;height:16px}
.rg-tier .act.muted{flex-direction:row;align-items:center;gap:5px;color:var(--rg-dim);font-weight:700}
.rg-tier .act.muted .rg-ic{width:13px;height:13px}
.rg-tier-bar{position:absolute;left:0;right:0;bottom:0;height:3px;background:rgba(43,33,28,0.08)}
.rg-tier-bar i{display:block;height:100%;background:var(--rg-gold);border-radius:0 2px 2px 0}
.rg-shopoffer{display:flex;align-items:center;justify-content:flex-start;gap:10px;width:100%;margin:0 0 10px;min-height:54px;text-align:left;border-radius:13px;padding:6px 12px 6px 6px;
  background:transparent;border:1.5px dashed rgba(43,33,28,0.26)}
.rg-shopoffer:hover{background:var(--rg-paper2)}
.rg-shopoffer.ok{border:1.5px solid var(--rg-gold2);background:rgba(246,185,59,0.18)}
.rg-shopoffer.ok:hover{background:rgba(246,185,59,0.3)}
.rg-shopoffer .rg-tier-art{flex:0 0 auto;background:var(--rg-paper2)}
.rg-shopoffer b{font:800 12px/1.2 var(--rg-font);letter-spacing:.08em;text-transform:uppercase;color:var(--rg-dim)}
.rg-shopoffer span{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px;font:700 14px/1.25 var(--rg-font);color:var(--rg-ink);white-space:normal}
.rg-shopoffer span small{font:600 12px/1.25 var(--rg-font);color:var(--rg-dim)}
.rg-shopoffer.ok span small{color:var(--rg-go2)}
.rg-shopoffer i{display:none}
.rg-shopoffer.ok i{display:block}
.rg-shopoffer em{font-style:normal;display:flex;color:var(--rg-dim)}
@media (max-width: 820px){.rg-shop-rail{display:none}}
`;

/** The level of the tier whose picture stands for the item: what he has on, or what comes next. */
export function heroLevel(it) {
  const tiers = it?.tiers || [];
  if (it?.have) {
    const lv = it.kind === "gear" && it.worn === 0 ? it.owned : it.worn;
    if (tiers.some((t) => t.level === lv)) return lv;
  }
  const nextTier = tiers.find((t) => t.state === "buy" || t.state === "short" || t.state === "free") || tiers.find((t) => t.level > 0) || tiers[0];
  return nextTier ? nextTier.level : 0;
}

/**
 * The shop on the page: ``button`` (the top bar's), ``offer`` (the run card's), and the screen.
 * ``hooks``: {buy(key), wear(key, level), use(launcher)}. ``update(model)`` draws shopModel's
 * content; ``open(focusKey)`` shows the screen (an item in focus), ``close()`` hides it.
 */
export function createShop(doc, hooks) {
  const style = doc.createElement("style");
  style.textContent = CSS;
  doc.head.appendChild(style);
  const el = (tag, cls, text) => {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  /** A line mark as an element. */
  const mark = (name) => {
    const h = el("span");
    h.innerHTML = glyph(name);
    return h.firstChild;
  };
  /** The picture of a tier in a small plate. */
  const plate = (key, level, cls = "rg-tier-art") => {
    const d = el("div", cls);
    d.innerHTML = itemArt(key, level);
    return d;
  };
  const button = el("button", "rg-btn rg-shopbtn", "Shop");
  button.type = "button";
  button.id = "btn-range-shop";
  button.style.pointerEvents = "auto";
  const dot = el("i");
  dot.hidden = true;
  button.appendChild(dot);
  const offer = el("button", "rg-btn rg-shopoffer");
  offer.type = "button";
  offer.id = "btn-range-shop-offer";
  const wrap = el("div", "rg-shopwrap");
  wrap.hidden = true;
  wrap.id = "range-shop";
  wrap.setAttribute("role", "dialog");
  wrap.setAttribute("aria-label", SHOP.title);
  const panel = el("div", "rg-shop");
  const head = el("div", "rg-shop-head");
  const title = el("h2");
  title.append(mark("shop"), SHOP.title);
  const money = el("div", "rg-shop-money", "$0");
  money.id = "range-shop-money";
  const close = el("button", "rg-btn", "Close");
  close.type = "button";
  close.id = "btn-shop-close";
  close.appendChild(el("kbd", "", "Esc"));
  head.append(title, money, close);
  const main = el("div", "rg-shop-main");
  const rail = el("nav", "rg-shop-rail");
  rail.setAttribute("aria-label", "Item classes");
  const body = el("div", "rg-shop-body");
  main.append(rail, body);
  panel.append(head, main);
  wrap.appendChild(panel);

  let model = null;
  let drawn = "";
  let focusKey = "";
  let focusUntil = 0;
  let railOn = "";
  const api = {
    button,
    offer,
    el: wrap,
    get isOpen() {
      return !wrap.hidden;
    },
    get model() {
      return model;
    },
    open(key = "") {
      wrap.hidden = false;
      focusKey = key || "";
      focusUntil = performance.now() + 1800;
      drawn = "";
      draw();
      const it = focusKey ? body.querySelector(`[data-item="${focusKey}"]`) : null;
      if (it?.scrollIntoView) it.scrollIntoView({ block: "nearest" });
      markRail();
    },
    close() {
      wrap.hidden = true;
      focusKey = "";
    },
    update(m) {
      model = m;
      drawOffer();
      dot.hidden = !(m && m.canBuy > 0);
      if (!wrap.hidden) {
        if (focusKey && performance.now() > focusUntil) {
          focusKey = "";
          drawn = "";
        }
        draw();
      }
    },
  };
  button.addEventListener("click", () => (api.isOpen ? api.close() : api.open()));
  offer.addEventListener("click", () => api.open(model?.offer?.key || ""));
  close.addEventListener("click", () => api.close());
  wrap.addEventListener("pointerdown", (ev) => {
    if (ev.target === wrap) api.close();
  });
  body.addEventListener("scroll", () => markRail(), { passive: true });

  /** The rail's entry of the class at the top of the list is on. */
  function markRail() {
    const top = body.getBoundingClientRect().top;
    let on = "";
    for (const sec of body.querySelectorAll(".rg-shop-class")) {
      if (!on || sec.getBoundingClientRect().top - top < 60) on = sec.dataset.class || "";
    }
    if (on === railOn) return;
    railOn = on;
    for (const b of rail.children) b.classList.toggle("on", b.dataset.class === on);
  }

  /** The tier that the card's offer names: the next one of that item. */
  function offerTier(o) {
    for (const c of model?.classes || []) {
      const it = c.items.find((i) => i.key === o.key);
      const t = it?.tiers.find((x) => x.state === "buy" || x.state === "short");
      if (t) return t.level;
    }
    return 1;
  }

  function drawOffer() {
    const o = model?.offer;
    const key = o ? `${o.key}|${o.label}|${o.ok}|${o.short}` : "none";
    if (offer.dataset.key === key) return;
    offer.dataset.key = key;
    offer.textContent = "";
    offer.classList.toggle("ok", Boolean(o?.ok));
    const txt = el("span");
    txt.appendChild(el("b", "", SHOP.title));
    if (o) {
      txt.append(`${o.label} · ${dollars(o.price * 100)}`);
      txt.appendChild(el("small", "", o.ok ? SHOP.words.offerOk : fill(SHOP.words.offerShort, { price: dollars(o.short) })));
      offer.appendChild(plate(o.key, offerTier(o)));
    } else txt.append(SHOP.words.allBought);
    const go = el("em");
    go.appendChild(mark("next"));
    offer.append(txt, el("i"), go);
  }

  function draw() {
    if (!model) return;
    money.textContent = model.freeLoadout ? SHOP.words.freeLoadout : dollars(model.money);
    money.classList.toggle("free", Boolean(model.freeLoadout));
    const key = JSON.stringify(model.classes) + String(model.freeLoadout) + focusKey;
    if (key === drawn) return;
    drawn = key;
    const top = body.scrollTop;
    body.textContent = "";
    rail.textContent = "";
    railOn = "";
    for (const c of model.classes) {
      const sec = el("section", "rg-shop-class");
      sec.dataset.class = c.key;
      sec.appendChild(el("h3", "", c.title));
      // The rail: the class, how many items it has, and a dot when he can buy one of them
      const r = el("button", "rg-rail");
      r.type = "button";
      r.dataset.class = c.key;
      r.id = `shop-class-${c.key}`;
      const can = c.items.some((it) => it.tiers.some((t) => t.state === "buy"));
      r.append(el("span", "", c.title), el("small", "", String(c.items.length)));
      if (can) r.appendChild(el("i"));
      r.addEventListener("click", () => sec.scrollIntoView({ block: "start" }));
      rail.appendChild(r);
      if (!c.items.length) {
        sec.appendChild(el("div", "rg-shop-empty", c.empty || SHOP.words.locked));
        body.appendChild(sec);
        continue;
      }
      const grid = el("div", "rg-shop-grid");
      for (const it of c.items) grid.appendChild(itemCard(it));
      sec.appendChild(grid);
      body.appendChild(sec);
    }
    body.scrollTop = top;
    markRail();
  }

  function itemCard(it) {
    const W = SHOP.words;
    const card = el("div", `rg-item${it.locked ? " locked" : ""}${it.key === focusKey ? " focus" : ""}`);
    card.dataset.item = it.key;
    const hd = el("div", "rg-item-head");
    hd.appendChild(plate(it.key, heroLevel(it), "rg-plate"));
    const info = el("div");
    const ttl = el("div", "rg-item-title");
    ttl.appendChild(el("b", "", it.name));
    if (it.locked) {
      const b = el("span", "rg-badge lock");
      b.append(mark("lock"), it.lockBadge || W.locked);
      ttl.appendChild(b);
    } else if (it.inUse) ttl.appendChild(el("span", "rg-badge use", W.inUse));
    else if (it.canUse) {
      const u = el("button", "rg-btn", W.use);
      u.type = "button";
      u.id = `shop-use-${it.key}`;
      u.addEventListener("click", () => hooks.use?.(it.key));
      ttl.appendChild(u);
    }
    info.append(ttl, el("p", "", it.text));
    hd.appendChild(info);
    card.appendChild(hd);
    const why = it.lock || it.useNote;
    if (why) {
      const p = el("p", "why");
      if (it.lock) p.appendChild(mark("lock"));
      p.append(why);
      card.appendChild(p);
    }
    const list = el("div", "rg-tiers");
    for (const t of it.tiers) {
      const row = el("div", `rg-tier ${t.state}`);
      row.dataset.level = String(t.level);
      const left = el("div", "rg-tier-text");
      left.append(el("b", "", t.name), el("small", "", t.line));
      const act = el("div", "act");
      const kind = it.kind === "launcher" || it.key === "sling_long" ? "launcher" : it.kind === "flight" ? "flight" : "gear";
      if (t.state === "on") {
        act.classList.add("on");
        act.append(mark("check"), W.on[kind]);
      } else if (t.state === "owned") {
        const b = el("button", "rg-btn", W.put[kind]);
        b.type = "button";
        b.id = `shop-wear-${it.key}-${t.level}`;
        b.addEventListener("click", () => hooks.wear?.(it.key, t.level));
        act.appendChild(b);
      } else if (t.state === "buy" || t.state === "short") {
        const b = el("button", `rg-btn${t.state === "buy" ? " primary" : ""}`, `${W.buy} ${dollars(t.price * 100)}`);
        b.type = "button";
        b.id = `shop-buy-${it.key}`;
        b.disabled = t.state !== "buy";
        b.addEventListener("click", () => hooks.buy?.(it.key));
        act.appendChild(b);
        if (t.state === "short") {
          act.appendChild(el("small", "", fill(W.short, { price: dollars(t.short) })));
          // How far he is: the share of the price that he has
          const price = Math.max(1, cents(t.price));
          const bar = el("div", "rg-tier-bar");
          const barFill = el("i");
          barFill.style.width = `${Math.round(100 * Math.max(0, Math.min(1, 1 - t.short / price)))}%`;
          bar.appendChild(barFill);
          row.appendChild(bar);
        }
      } else if (t.state === "free") {
        act.classList.add("muted");
        if (it.locked) act.appendChild(mark("lock"));
        act.append(W.free);
      } else {
        act.classList.add("muted");
        act.appendChild(mark("lock"));
        act.append(t.price != null ? dollars(t.price * 100) : "");
        if (t.after) left.appendChild(el("small", "", fill(W.after, { name: t.after })));
      }
      row.prepend(plate(it.key, t.level), left, act);
      list.appendChild(row);
    }
    card.appendChild(list);
    return card;
  }

  return api;
}
