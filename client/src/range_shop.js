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
 * one, so the screen still works with many more items.
 *
 * Toys (2026-12-08, the toy box): a class "Toys" with one shelf for each toy of the toy box
 * (SCENE.range.wallet.toys, server/toybox.py TOY_TIERS: one home). Its tiers are counts: "Yours" is
 * how many he owns, "Next" one more, "Later" the count after it. A toy is not worn: no "Also
 * yours" buttons. The free set (one of each course toy) is his from the start. The gold dot of
 * the Shop control counts the kit only: a toy is an extra, not the next step of the track.
 *
 * Shelves (2026-12-08, the progression brief): each item is one shelf with three places. "Yours":
 * the tier that he has on. "Next": the next tier with its picture, what the next run shows, and
 * its price on the button (gold when the wallet holds it; else what is missing and a bar of how
 * far he is). "Later": the tier after it as a dark outline. The player sees one step to take and
 * one step to want, not a list of all tiers. An owned tier that he does not wear is a small
 * button under "Yours" (gear's "None" takes it off). shopModel gives the places (``item.shelf``).
 */

import { buyLine, dollars } from "./range_logic.js";
import { glyph, itemArt } from "./range_look/ui_icons.js";
import { machineArt } from "./machine_icons.js";

/** The layout. Change these, not the code. A kit row of a kind with no class does not show. */
export const SHOP = Object.freeze({
  title: "Shop",
  classes: Object.freeze([
    // His machine on his track (server/machine.py, kind "machine"): more track, more pieces, stronger pieces
    Object.freeze({
      key: "machine",
      title: "Machine",
      kinds: Object.freeze(["machine"]),
      order: Object.freeze(["m_track", "m_kicker", "m_spring", "m_w_glass", "m_ramp", "m_w_crates", "m_tramp", "m_w_barrels", "m_fan", "m_w_tower", "m_deck", "m_balloons", "m_cannon", "m_rocket", "m_pump", "m_rollers", "m_press", "m_wobbler", "m_stretcher", "m_tube", "m_whirler"]),
    }),
    // The poses of his body (server/range_progress.py KIT, kind "pose"): one buy each, one at a time
    Object.freeze({ key: "moves", title: "Moves", kinds: Object.freeze(["pose"]), order: Object.freeze(["pose_spread", "pose_ball", "pose_brace", "pose_air"]) }),
    Object.freeze({ key: "launchers", title: "Launchers", kinds: Object.freeze(["launcher"]), order: Object.freeze(["sling", "cannon"]) }),
    Object.freeze({ key: "body", title: "Body gear", kinds: Object.freeze(["gear"]), order: Object.freeze(["helmet", "chestpad", "kneepads"]) }),
    Object.freeze({ key: "flight", title: "Flight gear", kinds: Object.freeze(["flight"]), order: Object.freeze(["glide", "rail"]), empty: "Nothing here yet." }),
    Object.freeze({ key: "toys", title: "Stage toys", kinds: Object.freeze(["toy"]), order: Object.freeze(["fan", "pad", "mattress", "spring", "balloons", "rocket"]) }),
  ]),
  // The words (plain). {name} a tier's name, {stage} a stage's number, {price} a price
  words: Object.freeze({
    none: "None",
    noneLine: "Nothing on: no protection.",
    // A tier that he has: gear is worn, a launcher's tier is fitted
    on: Object.freeze({ gear: "Worn", launcher: "Fitted", flight: "Worn", toy: "In your box", pose: "Yours", machine: "Yours" }),
    put: Object.freeze({ gear: "Wear", launcher: "Fit", flight: "Wear", toy: "Use", pose: "Use", machine: "Use" }),
    inUse: "In use",
    use: "Use",
    buy: "Buy",
    free: "Free",
    locked: "Locked",
    freeLoadout: "Free loadout",
    longCourses: "Your Track",
    longCourseOnly: "For Your Track: clear stage {stage} to open it.",
    // The wings act in the Spread: the Glide Suit is for sale when he owns the Spread
    needsSpread: "Spread first",
    needsSpreadLine: "Wings work in the Spread. Buy the Spread in Moves first.",
    // A pose that is not for sale yet: the stage that teaches the pose before it is not cleared
    poseLater: "Later",
    poseAfter: "For sale when you clear {stage}.",
    poseOpens: "The buy opens its stage: {stage}.",
    freeAt: "Free when you clear stage {stage}.",
    after: "After {name}.",
    short: "{price} more",
    pickFrom: "You can pick it from stage {stage}.",
    pickAtStart: "Pick it before a launch: Again, then Use.",
    offerOk: "You can buy it",
    offerShort: "{price} more to go",
    allBought: "All the kit is yours",
    lentKit: "This stage lends its kit",
    // The shelf's three places
    yours: "Yours",
    next: "Next",
    later: "Later",
    nothing: Object.freeze({ gear: "Nothing on", launcher: "Not yours yet", flight: "No wings", toy: "None yet", pose: "Not yours yet", machine: "None yet" }),
    // An item whose empty shelf has a word of its own (the rail and the booster are flight gear, and they are not wings)
    nothingOf: Object.freeze({ rail: "No rail", booster: "No booster" }),
    top: "Top tier",
    topLine: "The best there is.",
    dream: "Dream item",
    wearAlso: "Also yours:",
    takeOff: "Take off",
    // A launcher's next tier that his body cannot use yet (wallet.kit[].use: the launch that leaves
    // him whole is no faster with it). The shelf names the gear to buy first
    heldBy: "{top}. Buy the {gear} first: his body cannot take a faster launch yet.",
    heldBody: "{top}. His body cannot take a faster launch yet.",
  }),
});

const fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (_m, k) => (v[k] != null ? String(v[k]) : ""));
const cents = (dollarsIn) => Math.round((Number(dollarsIn) || 0) * 100);

/** The word on "Yours" when the player has no tier of an item: the item's own word, or its kind's. */
export function nothingWord(kind, key) {
  return SHOP.words.nothingOf[key] || SHOP.words.nothing[kind] || SHOP.words.none;
}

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
 * ``freeKit``: true on a course with a free loadout (none now: the long courses use the player's
 * kit); ``kit`` / ``glide``: the live tiers of such a loadout. Flight gear (the Glide Suit) is a
 * wallet row like the body gear. It is for sale when a long course is open (``wallet.courses``).
 * Returns {money, freeLoadout, classes: [{key, title, empty, items}], offer (the card's), offers (the wallet's next buys), canBuy}. An item: {key, name, text,
 * kind, owned, worn, have (he has a tier of it), locked, lock (what opens it), inUse, canUse, useNote,
 * tiers}. A tier: {level, name, line, price, state, short, after}; its state is "on" (worn or fitted),
 * "owned" (put it on), "buy", "short" (not the money yet), "free" (it comes with a clear) or "later"
 * (after the tier before it). Gear's "None" (take it off) shows only when he has a tier of it.
 * ``item.shelf``: {own (the tier on, or null), next (the one step to take: a buy, a free tier, or a
 * locked one; null at the top), later (the tier after it, or null), others (owned, not on), top}.
 */
export function shopModel({ wallet, launcher = "sling", levelIdx = 0, phase = "room", moneyCents = 0, freeKit = false, kit = null, glide = 0 }) {
  const money = Math.max(0, Math.round(Number(moneyCents) || 0));
  // The kit rows and the Toys shelves (rows of the kind "toy", in the same form)
  const rows = [
    ...(Array.isArray(wallet?.kit) ? wallet.kit : []),
    ...(Array.isArray(wallet?.toys) ? wallet.toys : []),
    ...(Array.isArray(wallet?.machine) ? wallet.machine : []), // his machine (server/machine.py)
  ];
  // Flight gear acts on the long courses: it is for sale when one of them is open
  const courses = Array.isArray(wallet?.courses) ? wallet.courses : [];
  const flightOpen = freeKit || courses.some((c) => c.open);
  const flightFrom = courses.reduce((m, c) => Math.min(m, Number(c.opens_after) || 0), Infinity);
  const pickFrom = Number(wallet?.launcher_pick_from) || 3;
  const stageNo = (Number(levelIdx) || 0) + 1;
  const W = SHOP.words;
  let canBuy = 0;
  const freeWorn = (row, maxLv) => {
    if (row.key === "glide") return Math.max(0, Math.min(maxLv, Math.round(Number(glide) || 0)));
    const t = kit?.tiers?.[row.key];
    if (t != null && Number.isFinite(Number(t))) return Math.max(0, Math.min(maxLv, Math.round(Number(t))));
    return maxLv;
  };
  // The line of a launcher tier that a gear holds back: the next tier of that gear by its name
  const heldLine = (row, t) => {
    const top = `${Math.round(Number(t.value) || 0)} m/s at a full pull`;
    const g = rows.find((r) => r.key === row.use.held);
    const gt = g && Array.isArray(g.tiers) ? g.tiers.find((x) => Number(x.level) === (Number(g.level) || 0) + 1) : null;
    return gt?.name ? fill(W.heldBy, { top, gear: gt.name }) : fill(W.heldBody, { top });
  };
  const courseName = (key) => String((Array.isArray(wallet?.courses) ? wallet.courses : []).find((c) => c.key === key)?.name || key || "");
  const item = (row) => {
    const isLauncher = row.kind === "launcher";
    const isFlight = row.kind === "flight";
    const isMachine = row.kind === "machine"; // a machine shelf is counted as a toy's: its tiers are counts
    const isToy = row.kind === "toy" || isMachine;
    const isPose = row.kind === "pose";
    const lent = freeKit && !isToy && !isPose; // a free loadout lends the kit, not toys and not poses
    const tiers = Array.isArray(row.tiers) ? row.tiers : [];
    const maxLv = tiers.reduce((m, t) => Math.max(m, Number(t.level) || 0), 0);
    const wearMin = Math.max(0, Number(row.wear_min) || 0);
    const owned = lent ? maxLv : Math.max(0, Number(row.level) || 0);
    const worn = isToy ? owned : lent ? Math.max(wearMin, freeWorn(row, maxLv)) : Number.isFinite(Number(row.worn)) ? Number(row.worn) : owned;
    const valueAt = (lv) => Number(tiers.find((t) => Number(t.level) === lv)?.value) || 0;
    // A launcher is his from its first real tier (the cannon comes with a clear); gear and flight gear
    // from tier 1; a toy when he owns one or more (the free set: one of each course toy)
    const have = lent ? true : isLauncher ? owned >= wearMin && valueAt(owned) > 0 : isToy ? valueAt(owned) > 0 : owned >= 1;
    // A pose comes after the pose before it: the stage that teaches that one is not cleared yet
    const poseShut = isPose && row.for_sale === false && owned < 1;
    // The wings act in the Spread (server/range_progress.py can_buy): no Spread, no wings for sale
    const spreadShut = row.key === "glide" && !lent && owned < 1 && !(Number(rows.find((r) => r.key === "pose_spread")?.level) >= 1);
    const shut = (isFlight && !flightOpen) || poseShut || spreadShut; // (flight gear: no long course is open yet)
    const out = [];
    for (const t of tiers) {
      const lv = Number(t.level);
      if (lv < wearMin || (!isLauncher && lv === 0 && !have)) continue;
      const prev = out.length ? out[out.length - 1] : null;
      const price = lent || t.price == null ? null : Number(t.price);
      let state;
      if (shut) state = "later";
      else if (lv <= owned && (have || lv === 0)) state = lv === worn ? "on" : "owned";
      else if (lv === owned + 1 || (isLauncher && !have && lv === wearMin)) {
        if (price == null) state = "free";
        else state = money >= cents(price) ? "buy" : "short";
      } else state = "later";
      if (state === "buy" && (!isToy || isMachine)) canBuy += 1;
      // The launcher's next tier, when it is of no use with the gear that he owns: say what to buy first
      const held = isLauncher && !lent && lv === owned + 1 && row.use && row.use.use === false;
      out.push({
        level: lv,
        name: lv === 0 && !isLauncher && !isFlight && !isToy ? W.none : t.name || row.name,
        line: held ? heldLine(row, t) : tierLine(row, t, isLauncher ? prev : null),
        held: held ? String(row.use.held || "") : "",
        value: Number(t.value) || 0,
        price,
        state,
        freeAt: t.free_at ?? null,
        dream: Boolean(t.dream),
        short: state === "short" ? cents(price) - money : 0,
        after: state === "later" && prev && !shut ? prev.name : "",
      });
    }
    const free = out.find((t) => t.state === "free");
    const locked = (isLauncher && !have) || shut;
    // The shelf: what he has on, the one step to take, the one step to want (a dark outline)
    const own = out.find((t) => t.state === "on") || null;
    const step =
      out.find((t) => t.state === "buy" || t.state === "short" || t.state === "free") ||
      out.find((t) => t.state === "later" && t.level > (have ? owned : -1)) ||
      null;
    const shelf = {
      own,
      next: step,
      later: step ? out.find((t) => t.level === step.level + 1) || null : null,
      others: isToy ? [] : out.filter((t) => t.state === "owned"),
      top: !step,
    };
    const inUse = isLauncher && have && row.key === launcher;
    const pickOpen = freeKit || stageNo >= pickFrom;
    let useNote = "";
    if (isLauncher && have && !inUse) useNote = !pickOpen ? fill(W.pickFrom, { stage: pickFrom }) : phase !== "room" ? W.pickAtStart : "";
    return {
      key: row.key,
      name: row.name,
      // (a pose: the shelf names the stage that the buy opens)
      text: (row.text || "") + (isPose && row.teach && owned < 1 ? " " + fill(W.poseOpens, { stage: courseName(row.teach) }) : ""),
      kind: row.kind,
      owned,
      worn,
      have,
      locked,
      lockBadge: poseShut ? W.poseLater : spreadShut ? W.needsSpread : shut ? W.longCourses : null,
      lock: !locked
        ? null
        : poseShut
          ? fill(W.poseAfter, { stage: courseName(row.after) })
          : spreadShut
            ? W.needsSpreadLine
          : shut
            ? fill(W.longCourseOnly, { stage: Number.isFinite(flightFrom) ? flightFrom : "" })
            : free?.freeAt
              ? fill(W.freeAt, { stage: free.freeAt })
              : W.locked,
      inUse,
      canUse: isLauncher && have && !inUse && pickOpen && phase === "room",
      useNote,
      tiers: out,
      shelf,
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

/**
 * The line of the card's Shop row when it has no offer, as a fact (ship-3, 2026-12-09: a stage that
 * lends its kit said "All the kit is yours", also on a new save with $0): the lent kit on such a
 * stage; "All the kit is yours" only when each item is at its top; else no line.
 */
export function offerLine(model) {
  if (!model || model.offer) return "";
  if (model.freeLoadout) return SHOP.words.lentKit;
  const items = (model.classes || []).flatMap((c) => c.items || []);
  return items.length && items.every((it) => it.shelf?.top) ? SHOP.words.allBought : "";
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
.rg-shop-empty{padding:14px 16px;border-radius:14px;border:1.5px dashed rgba(43,33,28,0.24);color:var(--rg-dim)}
.rg-item-title{display:flex;align-items:center;gap:8px;margin:0 0 3px}
.rg-item-title b{font:800 17px/1.2 var(--rg-font);flex:1;min-width:0}
.rg-badge{display:inline-flex;align-items:center;gap:5px;font:700 12px/1 var(--rg-font);padding:5px 9px;border-radius:999px;background:var(--rg-paper2);color:var(--rg-dim);white-space:nowrap}
.rg-badge .rg-ic{width:12px;height:12px}
.rg-badge.use{background:var(--rg-ink);color:var(--rg-chalk)}
.rg-badge.lock{background:var(--rg-paper3);color:var(--rg-ink)}
.rg-item-title .rg-btn{min-height:30px;padding:0 12px;font-size:13px}
.rg-tier-art{width:40px;height:40px;border-radius:10px;background:var(--rg-paper2);display:flex;align-items:center;justify-content:center}
.rg-tier-art .rg-art{width:90%;height:90%}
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
.rg-art{display:block;width:100%;height:100%}
.rg-shelves{display:flex;flex-direction:column;gap:12px}
.rg-shelf{display:grid;grid-template-columns:minmax(190px,0.82fr) 3fr;gap:14px;align-items:stretch;padding:12px 12px 0;border-radius:18px;background:#fffaf0;
  border:1px solid var(--rg-line);box-shadow:0 1px 0 rgba(43,33,28,0.08);transition:box-shadow .2s ease,border-color .2s ease}
.rg-shelf.focus{border-color:var(--rg-gold2);box-shadow:0 0 0 3px rgba(246,185,59,0.45)}
.rg-shelf.locked{background:var(--rg-paper)}
.rg-shelf-head{display:flex;flex-direction:column;gap:6px;padding:4px 0 14px 4px;min-width:0}
.rg-shelf-head p{margin:0;color:var(--rg-dim);font-size:13px}
.rg-shelf-head p.why{color:var(--rg-ink);font-weight:700;display:flex;align-items:center;gap:6px;padding:7px 10px;border-radius:10px;background:var(--rg-paper2)}
.rg-shelf-head p.why .rg-ic{width:14px;height:14px;flex:0 0 auto}
.rg-shelf-head .rg-item-title{flex-wrap:wrap}
/* The three places stand on a plank */
.rg-slots{display:grid;grid-template-columns:1fr 1.3fr 0.52fr;gap:10px;align-items:stretch;padding:0 4px 10px;
  border-bottom:7px solid #9a6a3c;border-radius:0 0 6px 6px;box-shadow:0 3px 0 rgba(43,33,28,0.22)}
.rg-slot{position:relative;display:grid;grid-template-columns:64px 1fr;grid-template-rows:auto 1fr;column-gap:10px;row-gap:4px;align-items:center;align-content:start;
  padding:8px 10px 9px 8px;border-radius:13px;background:var(--rg-paper);min-width:0;overflow:hidden}
.rg-slot>em{grid-column:1 / -1;font:800 10.5px/1 var(--rg-font);letter-spacing:.1em;text-transform:uppercase;font-style:normal;color:var(--rg-dim)}
.rg-slot .rg-slot-art{width:64px;height:64px;border-radius:13px;background:radial-gradient(circle at 50% 38%,#fff8e6 0,var(--rg-paper2) 78%);
  border:1px solid var(--rg-line);display:flex;align-items:center;justify-content:center}
.rg-slot .rg-slot-art .rg-art{width:88%;height:88%}
.rg-slot-text{min-width:0;display:flex;flex-direction:column;gap:2px}
.rg-slot-text b{font:800 14.5px/1.2 var(--rg-font)}
.rg-slot-text small{color:var(--rg-dim);font-size:12px;line-height:1.3}
.rg-slot-text .state{display:inline-flex;align-items:center;gap:5px;font:700 12.5px/1.2 var(--rg-font);color:var(--rg-go2)}
.rg-slot-text .state .rg-ic{width:15px;height:15px}
.rg-slot.own{background:rgba(63,157,98,0.13);box-shadow:inset 0 0 0 1.5px var(--rg-go)}
.rg-slot.own.none{background:var(--rg-paper);box-shadow:inset 0 0 0 1.5px rgba(43,33,28,0.14)}
.rg-slot.own.none .rg-slot-art{background:transparent;border-style:dashed}
.rg-slot.own.none .rg-slot-art .rg-art{filter:grayscale(1);opacity:0.22}
.rg-slot-more{grid-column:1 / -1;display:flex;flex-wrap:wrap;align-items:center;gap:5px;margin-top:4px;font:600 11.5px/1 var(--rg-font);color:var(--rg-dim)}
.rg-slot-more .rg-btn{min-height:24px;height:24px;padding:0 9px;font-size:11.5px;border-radius:8px}
.rg-slot.next{background:#fff3d6;box-shadow:inset 0 0 0 1.5px rgba(246,185,59,0.75)}
.rg-slot.next.short,.rg-slot.next.wait{background:var(--rg-paper);box-shadow:inset 0 0 0 1.5px rgba(43,33,28,0.14)}
.rg-slot.next.wait .rg-slot-art .rg-art{filter:grayscale(0.85);opacity:0.55}
.rg-slot.next .act{grid-column:1 / -1;display:flex;align-items:center;gap:10px;margin-top:5px;font:700 13px/1.2 var(--rg-font);font-variant-numeric:tabular-nums}
.rg-slot.next .act .rg-btn{min-height:34px;padding:0 14px;font-size:14px;border-radius:10px}
.rg-slot.next .act .rg-btn.primary::before{content:"";width:13px;height:13px;border-radius:50%;background:#ffe7a3;box-shadow:inset 0 0 0 2px var(--rg-gold2)}
.rg-slot.next .act .rg-btn:disabled{opacity:1;background:var(--rg-paper2);border-color:transparent;color:var(--rg-dim)}
.rg-slot.next .act small{font:700 12px/1.2 var(--rg-font);color:var(--rg-dim)}
.rg-slot.next .act .muted{display:inline-flex;align-items:center;gap:5px;color:var(--rg-dim)}
.rg-slot.next .act .muted .rg-ic{width:13px;height:13px}
.rg-slot.next .rg-tier-bar{height:4px}
.rg-slot.top{background:var(--rg-paper);box-shadow:inset 0 0 0 1.5px rgba(43,33,28,0.14)}
.rg-slot.top .rg-slot-art{background:transparent;border:0;color:var(--rg-gold2)}
.rg-slot.top .rg-slot-art .rg-ic{width:34px;height:34px}
.rg-dream{position:absolute;top:6px;right:7px;font:800 10px/1 var(--rg-font);letter-spacing:.06em;text-transform:uppercase;padding:4px 7px;border-radius:999px;
  background:var(--rg-ink);color:var(--rg-gold)}
/* Later: a dark outline of the tier after the next one */
.rg-slot.later{grid-template-columns:1fr;justify-items:center;background:transparent;box-shadow:inset 0 0 0 1.5px rgba(43,33,28,0.1);padding:8px 6px 9px}
.rg-slot.later>em{justify-self:start;padding-left:2px}
.rg-slot.later .rg-slot-art{background:transparent;border:0}
.rg-slot.later .rg-slot-art .rg-art{filter:brightness(0);opacity:0.62}
.rg-slot.last{grid-column:2 / -1}
@media (max-width: 820px){.rg-shop-rail{display:none}}
@media (max-width: 980px){.rg-shelf{grid-template-columns:1fr}.rg-shelf-head{padding-bottom:0}}
`;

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
    d.innerHTML = String(key).startsWith("m_") ? machineArt(key) : itemArt(key, level);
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
    } else {
      const line = offerLine(model);
      if (line) txt.append(line);
    }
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
      const shelves = el("div", "rg-shelves");
      for (const it of c.items) shelves.appendChild(shelfOf(it));
      sec.appendChild(shelves);
      body.appendChild(sec);
    }
    body.scrollTop = top;
    markRail();
  }

  /** One item as a shelf: its name and words, then "Yours", "Next" and "Later" on a plank. */
  function shelfOf(it) {
    const W = SHOP.words;
    const kind = ["launcher", "flight", "toy", "pose", "machine"].includes(it.kind) ? it.kind : "gear";
    // A toy's picture shows its count (client/src/range_look/ui_icons.js toyArt); the kit's, its tier
    const art = (tier) => (kind === "toy" || kind === "machine" ? Math.max(1, Number(tier?.value) || 0) : tier ? tier.level : 0);
    const shelf = el("div", `rg-shelf${it.locked ? " locked" : ""}${it.key === focusKey ? " focus" : ""}`);
    shelf.dataset.item = it.key;
    const hd = el("div", "rg-shelf-head");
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
    hd.append(ttl, el("p", "", it.text));
    const why = it.lock || it.useNote;
    if (why) {
      const p = el("p", "why");
      if (it.lock) p.appendChild(mark("lock"));
      p.append(why);
      hd.appendChild(p);
    }
    const slots = el("div", "rg-slots");
    const S = it.shelf || {};
    const text = (name, line) => {
      const d = el("div", "rg-slot-text");
      d.appendChild(el("b", "", name));
      if (line) d.appendChild(el("small", "", line));
      return d;
    };
    // Yours: the tier that he has on, and the other owned tiers as small buttons
    const bare = !S.own || (kind === "gear" && S.own.level === 0); // nothing on: a faint picture of the first tier
    const own = el("div", `rg-slot own${bare ? " none" : ""}`);
    own.dataset.slot = "own";
    own.appendChild(el("em", "", W.yours));
    if (!bare) {
      own.dataset.level = String(S.own.level);
      const t = text(S.own.name, S.own.line);
      const st = el("span", "state");
      st.append(mark("check"), W.on[kind]);
      t.appendChild(st);
      own.append(plate(it.key, art(S.own), "rg-slot-art"), t);
    } else {
      const first = it.tiers.find((t) => t.level > 0) || it.tiers[0];
      own.append(plate(it.key, art(first), "rg-slot-art"), text(nothingWord(kind, it.key), ""));
    }
    if (S.others?.length) {
      const more = el("div", "rg-slot-more");
      more.append(W.wearAlso);
      for (const t of S.others) {
        const off = kind === "gear" && t.level === 0; // gear's "None": the button says what it does
        const b = el("button", "rg-btn", off ? W.takeOff : t.name);
        b.type = "button";
        b.id = `shop-wear-${it.key}-${t.level}`;
        b.title = off ? W.takeOff : `${W.put[kind]}: ${t.name}`;
        b.addEventListener("click", () => hooks.wear?.(it.key, t.level));
        more.appendChild(b);
      }
      own.appendChild(more);
    }
    slots.appendChild(own);
    // Next: the one step to take, with its price on the button
    const n = S.next;
    if (n) {
      const wait = n.state === "later" || n.state === "free";
      const next = el("div", `rg-slot next${n.state === "short" ? " short" : ""}${wait ? " wait" : ""}`);
      next.dataset.slot = "next";
      next.dataset.level = String(n.level);
      next.dataset.state = n.state;
      next.appendChild(el("em", "", W.next));
      if (n.dream) next.appendChild(el("span", "rg-dream", W.dream));
      next.append(plate(it.key, art(n), "rg-slot-art"), text(n.name, n.line));
      const act = el("div", "act");
      if (n.state === "buy" || n.state === "short") {
        const b = el("button", `rg-btn${n.state === "buy" ? " primary" : ""}`, `${W.buy} ${dollars(n.price * 100)}`);
        b.type = "button";
        b.id = `shop-buy-${it.key}`;
        b.disabled = n.state !== "buy";
        b.addEventListener("click", () => hooks.buy?.(it.key));
        act.appendChild(b);
        if (n.state === "short") {
          act.appendChild(el("small", "", fill(W.short, { price: dollars(n.short) })));
          // How far he is: the share of the price that he has
          const price = Math.max(1, cents(n.price));
          const bar = el("div", "rg-tier-bar");
          const barFill = el("i");
          barFill.style.width = `${Math.round(100 * Math.max(0, Math.min(1, 1 - n.short / price)))}%`;
          bar.appendChild(barFill);
          next.appendChild(bar);
        }
      } else {
        const m = el("span", "muted");
        m.appendChild(mark("lock"));
        m.append(n.state === "free" ? W.free : n.price != null ? dollars(n.price * 100) : "");
        act.appendChild(m);
      }
      next.appendChild(act);
      slots.appendChild(next);
    } else {
      const top = el("div", "rg-slot top");
      top.dataset.slot = "next";
      top.dataset.state = "top";
      top.appendChild(el("em", "", W.next));
      const art = el("div", "rg-slot-art");
      art.appendChild(mark("check"));
      top.append(art, text(W.top, W.topLine));
      slots.appendChild(top);
    }
    // Later: the tier after it, as a dark outline (a thing to want, with no words). With no tier
    // after it, the place before it takes the room: the shelf ends there.
    if (S.later) {
      const later = el("div", "rg-slot later");
      later.dataset.slot = "later";
      later.dataset.level = String(S.later.level);
      later.appendChild(el("em", "", W.later));
      later.appendChild(plate(it.key, art(S.later), "rg-slot-art"));
      slots.appendChild(later);
    } else slots.lastChild.classList.add("last");
    shelf.append(hd, slots);
    return shelf;
  }

  return api;
}
