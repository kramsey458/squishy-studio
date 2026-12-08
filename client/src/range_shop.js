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
 */

import { buyLine, dollars } from "./range_logic.js";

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
.rg-shopwrap{position:fixed;inset:0;z-index:30;background:rgba(20,24,32,0.38);display:flex;align-items:flex-start;justify-content:center;
  padding:64px 24px 24px;box-sizing:border-box}
.rg-shopwrap[hidden]{display:none}
.rg-shop{width:min(1080px,100%);max-height:calc(100vh - 88px);display:flex;flex-direction:column;border-radius:20px;background:#f8f6f1;
  box-shadow:0 18px 60px rgba(17,24,39,0.35);color:#182234;font:500 14px/1.35 system-ui,-apple-system,"Segoe UI",sans-serif;overflow:hidden}
.rg-shop-head{display:flex;align-items:center;gap:12px;padding:16px 20px;border-bottom:1px solid rgba(24,34,52,0.1);background:#fff}
.rg-shop-head h2{margin:0;font:800 22px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;flex:1}
.rg-shop-money{padding:6px 14px;border-radius:999px;background:#ecfdf5;border:1px solid rgba(6,95,70,0.25);color:#065f46;
  font:800 17px/1.2 system-ui,sans-serif;font-variant-numeric:tabular-nums}
.rg-shop-body{overflow:auto;padding:8px 20px 20px}
.rg-shop-class h3{margin:16px 0 8px;font:800 13px/1.2 system-ui,sans-serif;letter-spacing:.06em;text-transform:uppercase;color:#6b7280}
.rg-shop-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.rg-shop-empty{padding:14px 16px;border-radius:14px;border:1px dashed rgba(24,34,52,0.2);color:#6b7280}
.rg-item{border-radius:16px;background:#fff;border:1px solid rgba(24,34,52,0.12);padding:14px;display:flex;flex-direction:column;gap:8px;
  transition:box-shadow .2s ease,border-color .2s ease}
.rg-item.focus{border-color:#2563eb;box-shadow:0 0 0 3px rgba(37,99,235,0.25)}
.rg-item.locked{background:#f3f2ee}
.rg-item-head{display:flex;align-items:center;gap:8px}
.rg-item-head b{font:800 17px/1.2 system-ui,sans-serif;flex:1}
.rg-badge{font:700 12px/1 system-ui,sans-serif;padding:5px 9px;border-radius:999px;background:#e5e7eb;color:#374151;white-space:nowrap}
.rg-badge.use{background:#dbeafe;color:#1e40af}
.rg-badge.lock{background:#fef3c7;color:#92400e;display:flex;align-items:center;gap:5px}
.rg-item p{margin:0;color:#4b5563;font-size:13px}
.rg-item .why{color:#92400e;font-weight:600}
.rg-tiers{display:flex;flex-direction:column;gap:6px;margin-top:2px}
.rg-tier{display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:12px;background:#f8f6f1}
.rg-tier.on{background:#ecfdf5;box-shadow:inset 0 0 0 2px rgba(6,95,70,0.35)}
.rg-tier.later,.rg-tier.free{opacity:.72}
.rg-tier > div:first-child{flex:1;min-width:0}
.rg-tier div b{display:block;font:700 14px/1.25 system-ui,sans-serif}
.rg-tier div small{display:block;color:#6b7280;font-size:12px}
.rg-tier .act{flex:0 0 auto;min-width:92px;text-align:right;font:700 13px/1.2 system-ui,sans-serif;white-space:nowrap}
.rg-tier .act .rg-btn{min-height:32px;padding:4px 12px;font-size:13px}
.rg-tier .act .rg-btn.primary{background:#2563eb;color:#fff;border-color:#1d4ed8}
.rg-tier .act .rg-btn:disabled{opacity:.55;cursor:default}
.rg-tier .act.on{color:#065f46}
.rg-tier .act.muted{color:#6b7280;font-weight:600}
.rg-shopoffer{display:flex;align-items:center;gap:10px;width:100%;margin:0 0 10px;min-height:48px;text-align:left;border-radius:14px;padding:8px 14px}
.rg-shopoffer b{font:800 16px/1.2 system-ui,sans-serif}
.rg-shopoffer span{flex:1;display:flex;flex-direction:column;font:600 13px/1.25 system-ui,sans-serif;color:#374151}
.rg-shopoffer span small{font-weight:600;font-size:12px;color:#6b7280}
.rg-shopoffer.ok span small{color:#065f46}
.rg-shopoffer i{width:9px;height:9px;border-radius:50%;background:#16a34a;display:none}
.rg-shopoffer.ok i{display:block}
.rg-shopoffer em{font-style:normal;font:700 18px/1 system-ui,sans-serif;color:#6b7280}
.rg-shopbtn i{display:inline-block;width:8px;height:8px;border-radius:50%;background:#16a34a;margin-left:6px;vertical-align:middle}
.rg-shopbtn i[hidden]{display:none}
`;

const LOCK_SVG = '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><rect x="2" y="5" width="8" height="6" rx="1.5" fill="currentColor"/><path d="M4 5V3.6a2 2 0 0 1 4 0V5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>';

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
  const title = el("h2", "", SHOP.title);
  const money = el("div", "rg-shop-money", "$0");
  money.id = "range-shop-money";
  const close = el("button", "rg-btn", "Close");
  close.type = "button";
  close.id = "btn-shop-close";
  close.appendChild(el("kbd", "", "Esc"));
  head.append(title, money, close);
  const body = el("div", "rg-shop-body");
  panel.append(head, body);
  wrap.appendChild(panel);

  let model = null;
  let drawn = "";
  let focusKey = "";
  let focusUntil = 0;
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

  function drawOffer() {
    const o = model?.offer;
    const key = o ? `${o.key}|${o.label}|${o.ok}|${o.short}` : "none";
    if (offer.dataset.key === key) return;
    offer.dataset.key = key;
    offer.textContent = "";
    offer.classList.toggle("ok", Boolean(o?.ok));
    const txt = el("span");
    if (o) {
      txt.append(`${o.label} · ${dollars(o.price * 100)}`);
      txt.appendChild(el("small", "", o.ok ? SHOP.words.offerOk : fill(SHOP.words.offerShort, { price: dollars(o.short) })));
    } else txt.append(SHOP.words.allBought);
    offer.append(el("b", "", SHOP.title), el("i"), txt, el("em", "", "›"));
  }

  function draw() {
    if (!model) return;
    money.textContent = model.freeLoadout ? SHOP.words.freeLoadout : dollars(model.money);
    const key = JSON.stringify(model.classes) + String(model.freeLoadout) + focusKey;
    if (key === drawn) return;
    drawn = key;
    const top = body.scrollTop;
    body.textContent = "";
    for (const c of model.classes) {
      const sec = el("section", "rg-shop-class");
      sec.dataset.class = c.key;
      sec.appendChild(el("h3", "", c.title));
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
  }

  function itemCard(it) {
    const W = SHOP.words;
    const card = el("div", `rg-item${it.locked ? " locked" : ""}${it.key === focusKey ? " focus" : ""}`);
    card.dataset.item = it.key;
    const hd = el("div", "rg-item-head");
    hd.appendChild(el("b", "", it.name));
    if (it.locked) {
      const b = el("span", "rg-badge lock");
      b.innerHTML = LOCK_SVG;
      b.append(it.lockBadge || W.locked);
      hd.appendChild(b);
    } else if (it.inUse) hd.appendChild(el("span", "rg-badge use", W.inUse));
    else if (it.canUse) {
      const u = el("button", "rg-btn", W.use);
      u.type = "button";
      u.id = `shop-use-${it.key}`;
      u.addEventListener("click", () => hooks.use?.(it.key));
      hd.appendChild(u);
    }
    card.appendChild(hd);
    card.appendChild(el("p", "", it.text));
    if (it.lock) card.appendChild(el("p", "why", it.lock));
    else if (it.useNote) card.appendChild(el("p", "why", it.useNote));
    const list = el("div", "rg-tiers");
    for (const t of it.tiers) {
      const row = el("div", `rg-tier ${t.state}`);
      row.dataset.level = String(t.level);
      const left = el("div");
      left.append(el("b", "", t.name), el("small", "", t.line));
      const act = el("div", "act");
      const kind = it.kind === "launcher" || it.key === "sling_long" ? "launcher" : it.kind === "flight" ? "flight" : "gear";
      if (t.state === "on") {
        act.classList.add("on");
        act.textContent = W.on[kind];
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
        if (t.state === "short") act.appendChild(el("small", "", fill(W.short, { price: dollars(t.short) })));
      } else if (t.state === "free") {
        act.classList.add("muted");
        act.textContent = W.free;
      } else {
        act.classList.add("muted");
        act.textContent = t.price != null ? dollars(t.price * 100) : "";
        if (t.after) left.appendChild(el("small", "", fill(W.after, { name: t.after })));
      }
      row.append(left, act);
      list.appendChild(row);
    }
    card.appendChild(list);
    return card;
  }

  return api;
}
