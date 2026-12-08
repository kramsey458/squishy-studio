/**
 * Money parts for the Range (docs/MVP.md): the wallet, the money pill that
 * counts up, the motes that flow to the pill, and the side log.
 *
 * The play room pays no money (the owner's decision, 2026-12-07), so nothing in
 * the room uses this module. It holds no room code: no tools, no shop, no ranks,
 * no protocol. The Range session wires it.
 *
 * - Pure parts (Node tests: tests/e2e/test_range_money.mjs): formatMoney,
 *   formatForce, createWallet, moteCount, usualPay, rollValue, addToLog,
 *   logLineText.
 * - Screen parts (a browser only): mountMoneyPill, mountMotes, mountSideLog.
 *   Each makes its own elements and styles, and each has destroy().
 *
 * The rule of the screen (docs/GAME.md §1): no text and no numbers over the
 * play space. The motes are dots with no text. The numbers go to the pill and
 * to the log at the side.
 */

// ---------------------------------------------------------------------------
// Numbers in words a player can read
// ---------------------------------------------------------------------------

/** A number in short form: 7, 950, 1.2k, 34k, 5.6M, 1.2B, 3.4T, then 1.2e15. */
export function shortNumber(v) {
  const x = Number(v);
  if (!Number.isFinite(x)) return "0";
  const a = Math.abs(x);
  if (a < 10) return String(Math.round(x * 100) / 100);
  if (a < 1000) return String(Math.round(x));
  for (const [div, suffix] of [
    [1e3, "k"],
    [1e6, "M"],
    [1e9, "B"],
    [1e12, "T"],
  ]) {
    const y = x / div;
    if (Math.abs(y) < 999.5) {
      return (Math.abs(y) < 10 ? String(Math.round(y * 10) / 10) : String(Math.round(y))) + suffix;
    }
  }
  return x.toExponential(1).replace("e+", "e");
}

/**
 * Money, in one form on the bar, the card and in the Shop: $0, $65, $0.42, $12.40, $1,234, then
 * short: $12k, $5.6M, $1.2B. A whole amount has no cents (the Range pays whole dollars).
 */
export function formatMoney(cents, currency = "$") {
  const c = Math.max(0, Math.round(Number(cents) || 0));
  const dollars = c / 100;
  if (dollars < 1000) return `${currency}${c % 100 === 0 ? dollars : dollars.toFixed(2)}`;
  if (dollars < 10000) return `${currency}${Math.floor(dollars).toLocaleString("en-US")}`;
  return `${currency}${shortNumber(dollars)}`;
}

/** A force in newtons: 840 N, 3.4 kN, 120 kN, 1.2 MN. */
export function formatForce(n) {
  const v = Math.max(0, Number(n) || 0);
  if (v < 1000) return `${Math.round(v)} N`;
  if (v < 10000) return `${(v / 1000).toFixed(1)} kN`;
  if (v < 1e6) return `${Math.round(v / 1000)} kN`;
  return `${(v / 1e6).toFixed(1)} MN`;
}

// ---------------------------------------------------------------------------
// The wallet
// ---------------------------------------------------------------------------

export const WALLET_FORMAT = "squishy-range-wallet";
export const WALLET_VERSION = 1;
export const MAX_WALLET_CENTS = 1e12;

function toCents(v) {
  const c = Math.round(Number(v));
  if (!Number.isFinite(c) || c <= 0) return 0;
  return Math.min(MAX_WALLET_CENTS, c);
}

/**
 * The money of one player, in whole cents. Never negative, never NaN, never
 * more than MAX_WALLET_CENTS. A spend that the wallet cannot pay changes nothing.
 * @param {{cents?: number}} [opts]
 */
export function createWallet(opts = {}) {
  let cents = toCents(opts.cents);
  let earned = 0;
  let spent = 0;
  return {
    get cents() {
      return cents;
    },
    get earnedCents() {
      return earned;
    },
    get spentCents() {
      return spent;
    },
    /** Take the server's number as it is (the server owns the money when it sends one). */
    set(v) {
      cents = toCents(v);
      return cents;
    },
    add(v) {
      const c = toCents(v);
      const before = cents;
      cents = Math.min(MAX_WALLET_CENTS, cents + c);
      earned += cents - before;
      return cents;
    },
    canAfford(v) {
      return toCents(v) <= cents;
    },
    /** @returns {boolean} true when paid */
    spend(v) {
      const c = toCents(v);
      if (c > cents) return false;
      cents -= c;
      spent += c;
      return true;
    },
    /** A small versioned blob for a save. */
    toJSON() {
      return { format: WALLET_FORMAT, version: WALLET_VERSION, cents, earned_cents: earned, spent_cents: spent };
    },
  };
}

/**
 * A wallet from a save blob. A missing, broken or unknown blob gives an empty
 * wallet and no error. A newer version keeps its money.
 */
export function walletFromJSON(blob) {
  if (!blob || typeof blob !== "object" || blob.format !== WALLET_FORMAT) return createWallet();
  const w = createWallet({ cents: blob.cents });
  return w;
}

// ---------------------------------------------------------------------------
// The motes and the count-up (pure parts)
// ---------------------------------------------------------------------------

export const MOTES = Object.freeze({ maxOnScreen: 12, maxPerPay: 6, minShare: 0.25 });

/**
 * How many motes a pay sends to the money pill: none under a quarter of the
 * usual pay (the pill only counts up), 1 under the usual pay, then one more
 * for each doubling, at most MOTES.maxPerPay.
 */
export function moteCount(cents, usualCents) {
  const c = Number(cents) || 0;
  if (c <= 0) return 0;
  const usual = Math.max(1, Number(usualCents) || c);
  const ratio = c / usual;
  if (ratio < MOTES.minShare) return 0;
  if (ratio < 1) return 1;
  return Math.min(MOTES.maxPerPay, 2 + Math.floor(Math.log2(ratio)));
}

/** The usual pay: a slow moving mean of the pays (the mote count is relative to it). */
export function usualPay(prevUsual, cents) {
  const c = Math.max(0, Number(cents) || 0);
  const u = Number(prevUsual) || 0;
  return u > 0 ? u * 0.92 + c * 0.08 : c;
}

export const ROLL_MS = 650;

/**
 * The number the pill shows during a count-up: ease-out cubic from `from` to
 * `to` in `ms`. A fall (a spend) shows at once.
 */
export function rollValue(from, to, t0, now, ms = ROLL_MS) {
  if (to <= from || ms <= 0) return to;
  const u = Math.min(1, Math.max(0, (now - t0) / ms));
  const e = 1 - (1 - u) ** 3;
  return Math.round(from + (to - from) * e);
}

// ---------------------------------------------------------------------------
// The side log (pure parts)
// ---------------------------------------------------------------------------

export const LOG = Object.freeze({ mergeMs: 1500, keep: 50, show: 5, fadeMs: 4000 });

/**
 * Add a paid act to the log (newest first). An act of the same group within
 * LOG.mergeMs of the newest line joins it ("+$3.40 · 3 hits · up to 5.0 kN").
 * An entry with no group (a wall broken, a record) never merges.
 * @param {object[]} log
 * @param {{cents:number, group?:string, many?:string, word?:string, forceN?:number, tag?:string}} entry
 * @param {number} now ms
 */
export function addToLog(log, entry, now) {
  if (!entry || !(Number(entry.cents) > 0)) return log;
  const group = entry.group || "";
  const top = log[0];
  if (group && top && top.group === group && now - top.at <= LOG.mergeMs) {
    top.cents += Math.round(entry.cents);
    top.n += 1;
    top.at = now;
    top.forceN = Math.max(top.forceN, Number(entry.forceN) || 0);
    return log;
  }
  log.unshift({
    group,
    many: entry.many || "",
    cents: Math.round(entry.cents),
    n: 1,
    at: now,
    first: now,
    forceN: Number(entry.forceN) || 0,
    word: entry.word || "",
    tag: entry.tag || "",
  });
  if (log.length > LOG.keep) log.length = LOG.keep;
  return log;
}

/** One log line: "+$1.20 · 3.4 kN · Wall 2", "+$3.40 · 3 hits · up to 5.0 kN". */
export function logLineText(e, currency = "$") {
  const parts = [`+${formatMoney(e.cents, currency)}`];
  if (e.n > 1) {
    parts.push(`${e.n} ${e.many || "acts"}`);
    if (e.forceN > 0) parts.push(`up to ${formatForce(e.forceN)}`);
  } else {
    if (e.forceN > 0) parts.push(formatForce(e.forceN));
    if (e.word) parts.push(e.word);
    if (e.tag) parts.push(e.tag);
  }
  return parts.join(" · ");
}

// ---------------------------------------------------------------------------
// Screen parts (a browser only)
// ---------------------------------------------------------------------------

const STYLE_ID = "range-money-style";
const CSS = `
.rm-pill{display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:999px;background:rgba(255,255,255,0.92);
  border:1px solid rgba(15,118,110,0.35);font-weight:800;font-size:14px;color:#065f46;font-variant-numeric:tabular-nums}
.rm-pill.rm-pulse{animation:rm-pulse 280ms ease-out}
.rm-pill.rm-pulse-big{animation:rm-pulse-big 560ms ease-out}
@keyframes rm-pulse{0%{transform:scale(1)}40%{transform:scale(1.04)}100%{transform:scale(1)}}
@keyframes rm-pulse-big{0%{transform:scale(1);box-shadow:0 0 0 0 rgba(16,185,129,0)}35%{transform:scale(1.08);box-shadow:0 0 0 5px rgba(16,185,129,0.28)}100%{transform:scale(1);box-shadow:0 0 0 0 rgba(16,185,129,0)}}
.rm-motes{position:fixed;inset:0;pointer-events:none;z-index:29;overflow:hidden}
.rm-mote{position:fixed;left:0;top:0;width:7px;height:7px;margin:-3.5px 0 0 -3.5px;border-radius:50%;opacity:0;will-change:transform,opacity;
  background:radial-gradient(circle,rgba(16,185,129,0.85) 0,rgba(16,185,129,0.35) 55%,rgba(16,185,129,0) 100%)}
.rm-mote[data-big]{width:15px;height:15px;margin:-7.5px 0 0 -7.5px;
  background:radial-gradient(circle,rgba(245,158,11,0.95) 0,rgba(245,158,11,0.38) 55%,rgba(245,158,11,0) 100%)}
.rm-log{position:fixed;z-index:15;pointer-events:none;display:flex;flex-direction:column;align-items:flex-end;gap:2px;width:230px;
  font-size:11.5px;font-weight:700;color:#334155;font-variant-numeric:tabular-nums;text-align:right}
.rm-log[hidden]{display:none}
.rm-log div{max-width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;text-shadow:0 0 3px #fff,0 0 2px #fff;transition:opacity 900ms ease-in}
.rm-log div[data-big]{color:#5b21b6}
.rm-log div.rm-old{opacity:0}
@media (prefers-reduced-motion: reduce){.rm-pill.rm-pulse,.rm-pill.rm-pulse-big{animation:none}.rm-log div{transition:none}}
`;

function injectStyles() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const st = document.createElement("style");
  st.id = STYLE_ID;
  st.textContent = CSS;
  document.head.appendChild(st);
}

function reducedMotion(opt) {
  if (typeof opt === "function") return Boolean(opt());
  if (typeof opt === "boolean") return opt;
  try {
    return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

/**
 * The money pill: shows a wallet's money and counts up to a new value.
 * @param {HTMLElement} host where the pill goes
 * @param {{currency?: string, reducedMotion?: boolean | (() => boolean)}} [opts]
 * @returns {{el: HTMLElement, set: (cents: number) => void, pulse: (big?: boolean) => void, destroy: () => void}}
 */
export function mountMoneyPill(host, opts = {}) {
  injectStyles();
  const currency = opts.currency || "$";
  const el = document.createElement("span");
  el.className = "rm-pill";
  el.setAttribute("aria-live", "polite");
  host.appendChild(el);
  let shown = null;
  let from = 0;
  let to = 0;
  let t0 = 0;
  let raf = 0;
  let pulseTimer = 0;
  const text = (c) => {
    // On the way to a whole amount the count shows whole dollars (no flicker of cents)
    const t = formatMoney(to % 100 === 0 ? Math.round(c / 100) * 100 : c, currency);
    if (el.textContent !== t) el.textContent = t;
  };
  const step = (now) => {
    raf = 0;
    shown = rollValue(from, to, t0, now);
    text(shown);
    if (shown !== to) raf = requestAnimationFrame(step);
  };
  return {
    el,
    set(cents) {
      const target = toCents(cents);
      if (shown === null || target <= shown || reducedMotion(opts.reducedMotion) || typeof requestAnimationFrame !== "function") {
        if (raf) cancelAnimationFrame(raf);
        raf = 0;
        shown = target;
        to = target;
        text(target);
        return;
      }
      if (target === to && raf) return;
      from = shown;
      to = target;
      t0 = performance.now();
      if (!raf) raf = requestAnimationFrame(step);
    },
    pulse(big = false) {
      if (reducedMotion(opts.reducedMotion)) return;
      if (!big && el.classList.contains("rm-pulse-big")) return;
      el.classList.remove("rm-pulse", "rm-pulse-big");
      void el.offsetWidth;
      el.classList.add(big ? "rm-pulse-big" : "rm-pulse");
      clearTimeout(pulseTimer);
      pulseTimer = setTimeout(() => el.classList.remove("rm-pulse", "rm-pulse-big"), big ? 600 : 320);
    },
    destroy() {
      if (raf) cancelAnimationFrame(raf);
      clearTimeout(pulseTimer);
      el.remove();
    },
  };
}

/**
 * The motes: small dots that fly from a point on the screen to the money pill
 * on a smooth curve. No text. At most MOTES.maxOnScreen at a time.
 * @param {{
 *   target: () => (Element | DOMRect | null),
 *   onLand?: (big: boolean) => void,
 *   avoid?: () => ({x: number, y: number, r: number} | null),
 *   reducedMotion?: boolean | (() => boolean),
 * }} opts `avoid` is a circle the motes never start in (Boop's face).
 * @returns {{send: (from: {x: number, y: number}, cents: number, big?: boolean) => number, destroy: () => void}}
 */
export function mountMotes(opts) {
  injectStyles();
  const layer = document.createElement("div");
  layer.className = "rm-motes";
  layer.setAttribute("aria-hidden", "true");
  document.body.appendChild(layer);
  const motes = [];
  for (let i = 0; i < MOTES.maxOnScreen; i++) {
    const m = document.createElement("div");
    m.className = "rm-mote";
    layer.appendChild(m);
    motes.push({ el: m, live: false, big: false, p: null, t0: 0, dur: 0 });
  }
  let raf = 0;
  let usual = 0;

  const targetPoint = () => {
    const t = opts.target?.();
    const r = t && typeof t.getBoundingClientRect === "function" ? t.getBoundingClientRect() : t;
    if (!r || !(r.width > 0)) return null;
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  };

  const step = (now) => {
    raf = 0;
    let any = false;
    for (const m of motes) {
      if (!m.live) continue;
      any = true;
      const u = (now - m.t0) / m.dur;
      if (u < 0) continue;
      if (u >= 1) {
        m.live = false;
        m.el.style.opacity = "0";
        opts.onLand?.(m.big);
        continue;
      }
      const e = u < 0.5 ? 2 * u * u : 1 - (-2 * u + 2) ** 2 / 2;
      const a = 1 - e;
      const [x0, y0, x1, y1, x2, y2] = m.p;
      const x = a * a * x0 + 2 * a * e * x1 + e * e * x2;
      const y = a * a * y0 + 2 * a * e * y1 + e * e * y2;
      const fade = u < 0.15 ? u / 0.15 : u > 0.85 ? (1 - u) / 0.15 : 1;
      m.el.style.opacity = String(0.85 * fade);
      m.el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) scale(${(1 - 0.35 * e).toFixed(3)})`;
    }
    if (any) raf = requestAnimationFrame(step);
  };

  return {
    /** Send the motes of one pay. Returns how many left. */
    send(fromPt, cents, big = false) {
      const n = moteCount(cents, usual);
      if (!big) usual = usualPay(usual, cents);
      if ((!n && !big) || reducedMotion(opts.reducedMotion)) return 0;
      const to = targetPoint();
      if (!to || !Number.isFinite(fromPt?.x) || !Number.isFinite(fromPt?.y)) return 0;
      let from = { x: fromPt.x, y: fromPt.y };
      const face = opts.avoid?.();
      if (face) {
        const dx = from.x - face.x;
        const dy = from.y - face.y;
        const d = Math.hypot(dx, dy);
        const need = face.r * 1.3 + 6;
        if (d < need) {
          const ux = d > 1 ? dx / d : to.x < face.x ? -1 : 1;
          const uy = d > 1 ? dy / d : 0;
          from = { x: face.x + ux * need, y: face.y + uy * need };
        }
      }
      const now = performance.now();
      const total = n + (big ? 1 : 0);
      let sent = 0;
      for (let k = 0; k < total; k++) {
        const m = motes.find((x) => !x.live);
        if (!m) break;
        const isBig = big && k === total - 1;
        m.live = true;
        m.big = isBig;
        if (isBig) m.el.dataset.big = "1";
        else delete m.el.dataset.big;
        const sx = from.x + (Math.random() - 0.5) * 14;
        const sy = from.y + (Math.random() - 0.5) * 14;
        const len = Math.hypot(to.x - sx, to.y - sy) || 1;
        // Bend the path up and away, in a smooth curve to the pill.
        let nx = -(to.y - sy) / len;
        let ny = (to.x - sx) / len;
        if (ny > 0) {
          nx = -nx;
          ny = -ny;
        }
        const bend = len * (0.18 + Math.random() * 0.12);
        m.p = [sx, sy, (sx + to.x) / 2 + nx * bend, (sy + to.y) / 2 + ny * bend, to.x, to.y];
        m.t0 = now + k * 55;
        m.dur = 720 + Math.random() * 180 + (isBig ? 140 : 0);
        m.el.style.opacity = "0";
        sent++;
      }
      if (sent && !raf) raf = requestAnimationFrame(step);
      return sent;
    },
    destroy() {
      if (raf) cancelAnimationFrame(raf);
      layer.remove();
    },
  };
}

/**
 * The side log: the newest paid acts, LOG.show lines, at the side of the
 * screen. A line fades LOG.fadeMs after its last act.
 * @param {HTMLElement} host
 * @param {{currency?: string, place?: () => ({right: number, top: number} | null)}} [opts]
 * @returns {{el: HTMLElement, add: (entry: object) => void, lines: () => string[], show: (on: boolean) => void, destroy: () => void}}
 */
export function mountSideLog(host, opts = {}) {
  injectStyles();
  const currency = opts.currency || "$";
  const el = document.createElement("div");
  el.className = "rm-log";
  el.setAttribute("aria-hidden", "true");
  host.appendChild(el);
  const log = [];
  const divs = new Map();
  let timer = 0;

  const place = () => {
    const at = opts.place?.();
    if (!at) return;
    el.style.right = `${Math.round(at.right)}px`;
    el.style.top = `${Math.round(at.top)}px`;
  };

  const render = () => {
    clearTimeout(timer);
    if (el.hidden) return;
    place();
    const now = performance.now();
    const show = log.slice(0, LOG.show);
    for (const [e, d] of divs) {
      if (!show.includes(e)) {
        d.remove();
        divs.delete(e);
      }
    }
    let young = false;
    show.forEach((e, i) => {
      let d = divs.get(e);
      if (!d) {
        d = document.createElement("div");
        if (!e.group) d.dataset.big = "1";
        divs.set(e, d);
      }
      const text = logLineText(e, currency);
      if (d.textContent !== text) {
        d.textContent = text;
        d.classList.remove("rm-old");
      }
      if (el.children[i] !== d) el.insertBefore(d, el.children[i] || null);
      if (now - e.at > LOG.fadeMs) d.classList.add("rm-old");
      else young = true;
    });
    if (young) timer = setTimeout(render, 500);
  };

  return {
    el,
    add(entry) {
      addToLog(log, entry, performance.now());
      render();
    },
    lines() {
      return log.map((e) => logLineText(e, currency));
    },
    show(on) {
      el.hidden = !on;
      if (on) render();
    },
    destroy() {
      clearTimeout(timer);
      el.remove();
    },
  };
}
