// The payout as motion: after a run, coins fly as motes from the place that
// earned them to the money pill. The goal's pay leaves the barrier or the
// target. The distance pay leaves the place where he landed. The airtime pay
// leaves the top of the flight. A larger share sends more motes and larger
// motes. No text and no number goes over the play space.
//
// The first part is plain logic (a plan from the pay lines, node can test it).
// The second part draws the motes in a browser.

/** The numbers of the motion. They are data: change them here. */
export const PAYOUT = Object.freeze({
  motes: 16, // the most motes of one payout
  base: 4, // the motes of a small pay (less than half of the usual pay)
  firstClear: 10, // a first clear sends this many motes or more
  sizeMin: 12, // px: the mote of a very small share
  sizeMax: 30, // px: the mote of the whole pay
  spreadMs: 760, // the last mote leaves this long after the first
  groupGapMs: 150, // one place starts this long after the place before it
  moteGapMs: 60, // the motes of one place leave this far apart
  flyMs: 520, // the shortest flight of a mote
  flyMsPerPx: 0.3, // a longer way takes longer
  flyMsMax: 900,
  edge: 26, // px: a place off the page sends its motes from this far inside the edge
  top: 62, // px: the bar at the top of the page
});

/** The places of a run, in the order of the run. */
export const PLACES = Object.freeze(["apex", "hit", "goal", "landing"]);

/** The place that earned a pay line of each kind. */
// A wrecking course (server/wreck.py): the wreck and the combo pay from the structure he hit, the chain from its end
export const PLACE_OF_KIND = Object.freeze({ first: "goal", clear: "goal", test: "goal", distance: "landing", air: "apex", wreck: "hit", combo: "hit", chain: "goal" });

/** The place that earned a medal of each goal ladder. */
export const PLACE_OF_MEDAL = Object.freeze({ distance: "landing", force: "hit", air: "apex", landing: "landing", moves: "goal" });

/** The place that earned one pay line ("apex", "hit", "goal" or "landing"). */
export function placeOf(line) {
  const kind = String(line?.kind || "");
  if (kind === "medal") return PLACE_OF_MEDAL[String(line?.key || "")] || "landing";
  return PLACE_OF_KIND[kind] || "landing";
}

/**
 * How many motes a pay sends: PAYOUT.base for a pay under half of the usual
 * pay, two more for a usual pay, two more for each doubling, at most
 * PAYOUT.motes. A first clear sends PAYOUT.firstClear or more. Never fewer
 * than the places.
 */
export function payoutMotes(cents, usualCents, places = 1, firstClear = false) {
  const c = Number(cents) || 0;
  if (c <= 0) return 0;
  const usual = Math.max(1, Number(usualCents) || c);
  const ratio = c / usual;
  let n = ratio < 0.5 ? PAYOUT.base : PAYOUT.base + 2 + 2 * Math.max(0, Math.floor(Math.log2(ratio)));
  if (firstClear) n = Math.max(n, PAYOUT.firstClear);
  return Math.max(Math.min(PAYOUT.motes, n), Math.min(PAYOUT.motes, Math.max(1, places)));
}

/**
 * The plan of a payout: one group for each place that earned money, in the
 * order of the run. A group has its cents, its share of the pay, its motes
 * and the size of its motes. A larger share gets more motes and larger motes.
 * Each mote carries a part of the cents: the parts add to the pay exactly.
 * @param {{kind: string, key?: string, cents: number}[]} lines the pay lines of the run
 * @param {number} [usualCents] the usual pay of a run (a larger pay sends more motes)
 * @returns {{total: number, count: number, groups: {place: string, cents: number, share: number, size: number,
 *   kinds: string[], motes: {cents: number, delayMs: number}[]}[]}}
 */
export function payoutPlan(lines, usualCents = 0) {
  const sums = new Map();
  let firstClear = false;
  for (const line of Array.isArray(lines) ? lines : []) {
    const cents = Math.round(Number(line?.cents) || 0);
    if (cents <= 0) continue;
    if (line.kind === "first") firstClear = true;
    const place = placeOf(line);
    const g = sums.get(place) || { place, cents: 0, kinds: [] };
    g.cents += cents;
    g.kinds.push(String(line.kind));
    sums.set(place, g);
  }
  const groups = PLACES.filter((p) => sums.has(p)).map((p) => sums.get(p));
  const total = groups.reduce((a, g) => a + g.cents, 0);
  if (total <= 0) return { total: 0, count: 0, groups: [] };
  const count = payoutMotes(total, usualCents, groups.length, firstClear);
  // The motes by share, and one mote or more for each place
  const quota = groups.map((g) => (count * g.cents) / total);
  const n = quota.map((x) => Math.max(1, Math.floor(x)));
  let left = count - n.reduce((a, b) => a + b, 0);
  const pick = (score, ok) => {
    let best = -1;
    for (let i = 0; i < n.length; i++) {
      if (ok(i) && (best < 0 || score(i) > score(best))) best = i;
    }
    return best;
  };
  for (; left > 0; left--) n[pick((i) => quota[i] - n[i], () => true)] += 1;
  for (; left < 0; left++) n[pick((i) => n[i] - quota[i], (i) => n[i] > 1)] -= 1;
  // The times: a place starts after the place before it, and all of it fits in PAYOUT.spreadMs
  const raw = [];
  groups.forEach((g, i) => {
    for (let k = 0; k < n[i]; k++) raw.push(i * PAYOUT.groupGapMs + k * PAYOUT.moteGapMs);
  });
  const last = Math.max(0, ...raw);
  const scale = last > PAYOUT.spreadMs ? PAYOUT.spreadMs / last : 1;
  return {
    total,
    count,
    groups: groups.map((g, i) => {
      const share = g.cents / total;
      const each = Math.floor(g.cents / n[i]);
      const motes = [];
      for (let k = 0; k < n[i]; k++) {
        motes.push({
          cents: k === n[i] - 1 ? g.cents - each * (n[i] - 1) : each,
          delayMs: Math.round((i * PAYOUT.groupGapMs + k * PAYOUT.moteGapMs) * scale),
        });
      }
      return {
        place: g.place,
        cents: g.cents,
        share,
        size: Math.round(PAYOUT.sizeMin + (PAYOUT.sizeMax - PAYOUT.sizeMin) * Math.sqrt(share)),
        kinds: g.kinds,
        motes,
      };
    }),
  };
}

/**
 * A point of the page for a place. A place off the page (the top of a long
 * flight) goes to the edge of the page in its direction: `off` is then true.
 */
export function pagePoint(pt, width, height) {
  const x = Number(pt?.x);
  const y = Number(pt?.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
  const x0 = PAYOUT.edge;
  const x1 = Math.max(x0, width - PAYOUT.edge);
  const y0 = PAYOUT.top + PAYOUT.edge;
  const y1 = Math.max(y0, height - PAYOUT.edge);
  const cx = Math.min(x1, Math.max(x0, x));
  const cy = Math.min(y1, Math.max(y0, y));
  return { x: cx, y: cy, off: cx !== x || cy !== y };
}

/**
 * The page point of each place of a plan. A place that the run does not have
 * uses the nearest place that it has: a goal with no known point uses the
 * last hit, a hit uses the goal, and each of them ends at the landing place.
 * @param {{apex?: object, hit?: object, goal?: object, landing?: object}} places points of the page (x, y)
 * @returns {Record<string, {x: number, y: number, off: boolean}>}
 */
export function payoutPoints(places, width, height) {
  const at = (key) => pagePoint(places?.[key], width, height);
  const landing = at("landing") || { x: width / 2, y: height / 2, off: false };
  return {
    apex: at("apex") || landing,
    hit: at("hit") || at("goal") || landing,
    goal: at("goal") || at("hit") || landing,
    landing,
  };
}

/** How long one mote flies, by the length of its way (ms). */
export function flyMs(lengthPx) {
  return Math.min(PAYOUT.flyMsMax, PAYOUT.flyMs + PAYOUT.flyMsPerPx * Math.max(0, Number(lengthPx) || 0));
}

// ---------------------------------------------------------------------------
// The screen part (a browser only)
// ---------------------------------------------------------------------------

const STYLE_ID = "range-payout-style";
const CSS = `
.rp-layer{position:fixed;inset:0;pointer-events:none;z-index:29;overflow:hidden}
.rp-mote{position:fixed;left:0;top:0;border-radius:50%;opacity:0;will-change:transform,opacity;
  background:radial-gradient(circle at 36% 32%,#fff1c2 0 20%,#f5b82e 24% 100%);
  box-shadow:inset 0 0 0 1.5px #c98a10,0 0 8px rgba(245,184,46,0.55)}
.rp-ring{position:fixed;left:0;top:0;width:64px;height:64px;margin:-32px 0 0 -32px;border-radius:50%;opacity:0;
  border:3px solid rgba(255,214,102,0.95);box-shadow:0 0 10px rgba(245,184,46,0.5);box-sizing:border-box;will-change:transform,opacity}
`;

function injectStyles() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const st = document.createElement("style");
  st.id = STYLE_ID;
  st.textContent = CSS;
  document.head.appendChild(st);
}

function lessMotion(opt) {
  if (typeof opt === "function") return Boolean(opt());
  if (typeof opt === "boolean") return opt;
  try {
    return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

/**
 * The motes of a payout. `start` sends the motes of a plan from their places
 * to the target. `onCents` gets the cents of each mote when it lands, and
 * `last` is true for the last one. `skip` ends the motion at once: the cents
 * that did not land come in one call.
 * @param {{
 *   target: () => (Element | null),
 *   onCents: (cents: number, last: boolean, skipped: boolean) => void,
 *   reducedMotion?: boolean | (() => boolean),
 * }} opts
 */
export function mountPayout(opts) {
  injectStyles();
  const layer = document.createElement("div");
  layer.className = "rp-layer";
  layer.setAttribute("aria-hidden", "true");
  document.body.appendChild(layer);
  const pool = [];
  for (let i = 0; i < PAYOUT.motes; i++) {
    const m = document.createElement("div");
    m.className = "rp-mote";
    layer.appendChild(m);
    pool.push({ el: m, live: false, p: null, t0: 0, dur: 0, cents: 0 });
  }
  const rings = [];
  for (let i = 0; i < PLACES.length; i++) {
    const r = document.createElement("div");
    r.className = "rp-ring";
    layer.appendChild(r);
    rings.push({ el: r, live: false, x: 0, y: 0, t0: 0 });
  }
  const RING_MS = 420;
  let raf = 0;
  let owed = 0; // the cents of the motes in the air
  let runs = 0;
  let skips = 0;
  let last = null; // the last payout, for the tests

  const hideAll = () => {
    for (const m of pool) {
      m.live = false;
      m.el.style.opacity = "0";
    }
    for (const r of rings) {
      r.live = false;
      r.el.style.opacity = "0";
    }
  };

  const step = (now) => {
    raf = 0;
    let any = false;
    for (const r of rings) {
      if (!r.live) continue;
      const u = (now - r.t0) / RING_MS;
      if (u >= 1) {
        r.live = false;
        r.el.style.opacity = "0";
        continue;
      }
      any = true;
      if (u < 0) continue;
      r.el.style.opacity = String(0.8 * (1 - u));
      r.el.style.transform = `translate3d(${r.x.toFixed(1)}px, ${r.y.toFixed(1)}px, 0) scale(${(0.3 + 0.9 * u).toFixed(3)})`;
    }
    for (const m of pool) {
      if (!m.live) continue;
      const u = (now - m.t0) / m.dur;
      if (u >= 1) {
        m.live = false;
        m.el.style.opacity = "0";
        owed -= m.cents;
        const end = !pool.some((x) => x.live);
        opts.onCents(m.cents, end, false);
        continue;
      }
      any = true;
      if (u < 0) continue;
      // Slow start, fast end: the coin falls into the pill
      const e = u * u * (3 - 2 * u);
      const a = 1 - e;
      const [x0, y0, x1, y1, x2, y2] = m.p;
      const x = a * a * x0 + 2 * a * e * x1 + e * e * x2;
      const y = a * a * y0 + 2 * a * e * y1 + e * e * y2;
      m.el.style.opacity = String(u < 0.12 ? u / 0.12 : u > 0.92 ? Math.max(0.3, (1 - u) / 0.08) : 1);
      m.el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) scale(${(1 - 0.3 * e).toFixed(3)})`;
    }
    if (any) raf = requestAnimationFrame(step);
  };

  const api = {
    /** True while a mote is in the air. */
    get active() {
      return pool.some((m) => m.live);
    },
    /**
     * Start the payout of a plan (payoutPlan) from the points of its places
     * (payoutPoints). Returns the number of motes. 0: nothing flies (less
     * motion is set, or the pill is not on the page) and the caller pays at once.
     */
    start(plan, points) {
      api.skip();
      if (!plan || !plan.count || lessMotion(opts.reducedMotion) || typeof requestAnimationFrame !== "function") return 0;
      const t = opts.target?.();
      const rect = t?.getBoundingClientRect?.();
      if (!rect || !(rect.width > 0)) return 0;
      const to = { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
      const now = performance.now();
      let sent = 0;
      let ring = 0;
      const seen = [];
      for (const g of plan.groups) {
        const from = points?.[g.place];
        if (!from) continue;
        if (!from.off && ring < rings.length) {
          const r = rings[ring++];
          r.live = true;
          r.x = from.x;
          r.y = from.y;
          r.t0 = now + (g.motes[0]?.delayMs || 0);
        }
        const spread = 8 + g.size;
        for (const part of g.motes) {
          const m = pool.find((x) => !x.live);
          if (!m) break;
          const sx = from.x + (Math.random() - 0.5) * spread;
          const sy = from.y + (Math.random() - 0.5) * spread;
          const len = Math.hypot(to.x - sx, to.y - sy) || 1;
          // The way bends up and away, in a smooth curve to the pill. A way that starts near the
          // top of the page bends down: no mote leaves the page or goes over the bar.
          let nx = -(to.y - sy) / len;
          let ny = (to.x - sx) / len;
          if (ny > 0) {
            nx = -nx;
            ny = -ny;
          }
          const bend = len * (0.14 + Math.random() * 0.12);
          if ((sy + to.y) / 2 + ny * bend < PAYOUT.top + PAYOUT.edge) {
            nx = -nx;
            ny = -ny;
          }
          m.live = true;
          m.cents = part.cents;
          m.p = [sx, sy, (sx + to.x) / 2 + nx * bend, (sy + to.y) / 2 + ny * bend, to.x, to.y];
          m.t0 = now + part.delayMs;
          m.dur = flyMs(len);
          m.el.style.width = `${g.size}px`;
          m.el.style.height = `${g.size}px`;
          m.el.style.margin = `${-g.size / 2}px 0 0 ${-g.size / 2}px`;
          m.el.style.opacity = "0";
          owed += part.cents;
          sent++;
        }
        seen.push({ place: g.place, cents: g.cents, share: g.share, size: g.size, motes: g.motes.length, from: { x: from.x, y: from.y }, off: Boolean(from.off) });
      }
      if (!sent) return 0;
      runs++;
      last = { total: plan.total, motes: sent, groups: seen, skipped: false };
      if (!raf) raf = requestAnimationFrame(step);
      return sent;
    },
    /** End the motion at once. The cents in the air come in one call. Returns true when a payout was in the air. */
    skip() {
      if (!api.active) return false;
      const rest = owed;
      owed = 0;
      hideAll();
      skips++;
      if (last) last.skipped = true;
      opts.onCents(rest, true, true);
      return true;
    },
    /** For the tests: the last payout and the counts. */
    state() {
      return { active: api.active, runs, skips, last: last ? JSON.parse(JSON.stringify(last)) : null };
    },
    destroy() {
      if (raf) cancelAnimationFrame(raf);
      layer.remove();
    },
  };
  return api;
}
