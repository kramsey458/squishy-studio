/**
 * His machine on his track: the plain rules of the page (server/machine.py is the one home).
 *
 * The server says what each piece is (HELLO.range.machine) and what stands on the track
 * (SCENE.range.machine). These functions mirror the server's rules so that the ghost of a held piece
 * is green where the server takes it and red where it does not. The server checks each place again.
 * No DOM and no three.js here: node tests can load this file.
 */

/** A small set of pieces for a page that has no HELLO yet (the server's copy is used once it comes). */
export const MACHINE_FALLBACK = Object.freeze({
  order: ["kicker", "spring", "button", "w_glass", "ramp", "weight", "seesaw", "w_crates", "conveyor", "tramp", "w_barrels", "fan", "w_tower", "deck", "zipline", "balloons", "cannon", "rocket", "pump", "rollers", "press", "wobbler", "stretcher", "tube", "whirler"],
  pieces: {},
  track: [[60, 12]],
  build_from: 2.5,
  air_min_h: 1.6,
  gap: 0.2,
  air_gap: 2.2,
  deck: { half: 4, thick: 0.35, min_h: 2, clear: 1.8, gap: 0.3, air_clear: 1.2 },
  reach: { ground: 1.15, air: 1.9, whirl_arm: 2.6, tramp_deck: 0.62, roller_gap: 0.55, tramp: 2.2 },
});

/** A place is kept to the centimetre on the server: the page snaps to 5 cm (no jitter in the ghost). */
export const SNAP_M = 0.05;

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/** The spec of a piece (HELLO.range.machine.pieces[key]), or null. */
export function specOf(hello, key) {
  return hello?.pieces?.[key] || null;
}

/** True for a piece that hangs in the air (on a post); false for a piece on the ground. */
export function isAir(hello, key) {
  return specOf(hello, key)?.where === "air";
}

/** True for a platform: a deck on legs that ground pieces stand on. */
export function isDeck(hello, key) {
  return specOf(hello, key)?.where === "deck";
}

/** The blocks of a breakable (HELLO.range.machine.pieces[key].wreck), or null for a piece that acts. */
export function wreckOf(hello, key) {
  return specOf(hello, key)?.wreck || null;
}

/** True for a piece with a push arrow (a platform has none; of the breakables only the barrels' blast has one). */
export function hasArrow(hello, key) {
  if (isDeck(hello, key) || key === "button" || key === "weight") return false; // (a weight shows its drop line)
  const w = wreckOf(hello, key);
  return !w || (Array.isArray(w.kick) && w.kick.some((k) => Number(k) > 0));
}

/** True for a piece that the player sets high (an air piece or a platform): x and h. */
export function setsHeight(hello, key) {
  const w = specOf(hello, key)?.where;
  return w === "air" || w === "deck";
}

function deckRule(hello) {
  return { ...MACHINE_FALLBACK.deck, ...(hello?.deck || {}) };
}

const ON_H = 1e-3;

/** The deck whose top is at h and that holds x +- hx, or null. */
export function deckUnder(hello, pieces, x, h, hx = 0, skip = []) {
  const D = deckRule(hello);
  for (const p of Array.isArray(pieces) ? pieces : []) {
    if (!isDeck(hello, p.key) || skip.includes(p.id)) continue;
    if (Math.abs(p.h - h) <= ON_H && x - hx >= p.x - D.half - 1e-6 && x + hx <= p.x + D.half + 1e-6) return p;
  }
  return null;
}

/** The ground pieces that stand on a deck. */
export function ridersOf(hello, pieces, deck) {
  const D = deckRule(hello);
  return (Array.isArray(pieces) ? pieces : []).filter(
    (p) => specOf(hello, p.key)?.where === "ground" && p.h > 0 && Math.abs(p.h - deck.h) <= ON_H && Math.abs(p.x - deck.x) <= D.half + 1e-6,
  );
}

/** The angle range of a piece that turns: [min, max, start] in degrees, or null. */
export function turnOf(hello, key) {
  const t = specOf(hello, key)?.turn;
  return Array.isArray(t) && t.length === 3 ? t.map(Number) : null;
}

/** A piece's angle, kept in its range (the start angle when none is given). */
export function clampTurn(hello, key, a) {
  const t = turnOf(hello, key);
  if (!t) return 0;
  const v = a == null || a === "" ? NaN : Number(a);
  return Number.isFinite(v) ? clamp(v, t[0], t[1]) : t[2];
}

/**
 * True when a piece may stand at (x, h) on the track (server/machine.py Machine.fits).
 * ``scene``: SCENE.range.machine ({length, ceiling, pieces}); ``skip``: the id of the piece that moves.
 */
export function pieceFits(hello, scene, key, x, h, skip = -1) {
  const spec = specOf(hello, key);
  if (!spec || !scene || !Number.isFinite(x) || !Number.isFinite(h)) return false;
  const skips = Array.isArray(skip) ? skip : [skip];
  const hx = Number(spec.half_x) || 0;
  const from = Number(hello.build_from) || 2.5;
  if (x - hx < from || x + hx > Number(scene.length)) return false;
  // A house, a heap or a mesa of a place stands there (server/range_zones.py SOLIDS)
  const clear = Number(hello.solid_clear) || 0.5;
  for (const s of Array.isArray(hello.solids) ? hello.solids : []) {
    if (s[1] > x - hx && s[0] < x + hx && h < s[2] + clear) return false;
  }
  const others = (Array.isArray(scene.pieces) ? scene.pieces : []).filter((p) => !skips.includes(p.id));
  const D = deckRule(hello);
  if (spec.where === "deck") {
    if (h < D.min_h || h > Number(scene.ceiling)) return false;
    for (const p of others) {
      const w = specOf(hello, p.key)?.where;
      if (w === "deck" && Math.abs(p.x - x) < 2 * D.half + D.gap && Math.abs(p.h - h) < D.clear) return false;
      if (w === "air" && Math.abs(p.x - x) < D.half + 0.6 && p.h - h > -D.thick - D.air_clear && p.h - h < D.air_clear) return false;
    }
    return true;
  }
  if (spec.where === "air") {
    if (h < Number(hello.air_min_h) || h > Number(scene.ceiling)) return false;
    for (const p of others) {
      const w = specOf(hello, p.key)?.where;
      if (w === "air") {
        const ph = Number(specOf(hello, p.key)?.half_x) || 0;
        if (Math.hypot(p.x - x, p.h - h) < Number(hello.air_gap) + 0.5 * (hx + ph)) return false;
      } else if (w === "deck" && Math.abs(p.x - x) < D.half + 0.6 && h - p.h > -D.thick - D.air_clear && h - p.h < D.air_clear) return false;
    }
    return true;
  }
  if (h > 0 && !deckUnder(hello, others, x, h, hx)) return false;
  const gap = Number(hello.gap) || 0;
  for (const p of others) {
    if (specOf(hello, p.key)?.where !== "ground" || Math.abs((p.h || 0) - h) > ON_H) continue;
    const ph = Number(specOf(hello, p.key)?.half_x) || 0;
    if (x + hx + gap > p.x - ph && x - hx - gap < p.x + ph) return false;
  }
  return true;
}

/**
 * Where a held piece goes for a pointer at (x, y) in metres from the launcher's foot: {x, h, ok}.
 * A ground piece sits on the ground; an air piece at the pointer's height (in the track's limits).
 */
export function spotFor(hello, scene, key, x, y, skip = -1) {
  const spec = specOf(hello, key);
  if (!spec || !scene) return null;
  const hx = Number(spec.half_x) || 0;
  const from = Number(hello.build_from) || 2.5;
  const len = Number(scene.length) || 60;
  const snap = (v) => Math.round(v / SNAP_M) * SNAP_M;
  let sx = snap(clamp(x, from + hx, Math.max(from + hx, len - hx)));
  let sh = 0;
  const ceil = Number(scene.ceiling) || 12;
  if (spec.where === "air") sh = snap(clamp(y, Number(hello.air_min_h) || 1.6, Math.max(Number(hello.air_min_h) || 1.6, ceil)));
  else if (spec.where === "deck") {
    const lo = deckRule(hello).min_h;
    sh = Math.round(clamp(y, lo, Math.max(lo, ceil)) / 0.25) * 0.25; // a deck snaps to 25 cm: decks line up
  } else {
    // A ground piece over a platform stands on it: the highest deck whose top is under the pointer
    const D = deckRule(hello);
    const skips = Array.isArray(skip) ? skip : [skip];
    let best = null;
    for (const p of scene.pieces || []) {
      if (!isDeck(hello, p.key) || skips.includes(p.id)) continue;
      if (Math.abs(x - p.x) > D.half + 0.3 || y < p.h - 0.5 || y > p.h + 3.0) continue;
      if (!best || p.h > best.h) best = p;
    }
    if (best) {
      sh = best.h;
      sx = snap(clamp(x, best.x - D.half + hx, best.x + D.half - hx));
    }
  }
  // Off the track's end, or under the pier: the ghost shows at the pointer, red
  const off = x < from + hx - 0.6 || x > len - hx + 0.6;
  return { x: +sx.toFixed(2), h: +sh.toFixed(2), ok: !off && pieceFits(hello, scene, key, sx, sh, skip) };
}

/** The placed piece under a point (x, y) in metres from the launcher's foot, or null. */
export function pieceAt(hello, pieces, x, y) {
  let best = null;
  let bestD = Infinity;
  for (const p of Array.isArray(pieces) ? pieces : []) {
    const spec = specOf(hello, p.key);
    if (!spec) continue;
    const hx = Number(spec.half_x) || 0.8;
    let d;
    if (spec.where === "air") {
      d = Math.hypot(x - p.x, y - p.h);
      if (d > Math.max(1.1, 0.8 * hx)) continue;
    } else if (spec.where === "deck") {
      const D = deckRule(hello);
      if (Math.abs(x - p.x) > D.half + 0.1 || y < p.h - D.thick - 0.35 || y > p.h + 0.3) continue;
      d = 2.0 + Math.abs(x - p.x) / D.half; // a piece that stands on the deck wins over the deck
    } else {
      const base = Number(p.h) || 0;
      const top = Number(spec.wreck?.top) || ({ fan: 1.2, rollers: 1.6, press: 2.8, pump: 1.5, wobbler: 1.0, button: 0.7, seesaw: 1.6, conveyor: 0.8 }[p.key] ?? 1.3);
      if (Math.abs(x - p.x) > hx + 0.25 || y < base - 0.4 || y > base + top) continue;
      d = Math.abs(x - p.x);
    }
    if (d < bestD) {
      bestD = d;
      best = p;
    }
  }
  return best;
}

/** The handle that turns a piece: the tip of its push arrow, in metres from the launcher's foot. */
export function turnHandle(hello, p) {
  const t = turnOf(hello, p.key);
  if (!t) return null;
  const a = (clampTurn(hello, p.key, p.a) * Math.PI) / 180;
  const [cx, cy] = pieceCentre(hello, p);
  const r = HANDLE_R[p.key] ?? 1.6;
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}

/** How far the turn handle sits from the piece's centre (m). */
export const HANDLE_R = Object.freeze({ kicker: 1.5, ramp: 2.0, rocket: 1.6, cannon: 1.9, stretcher: 1.8, whirler: 3.2, wobbler: 1.8, tube: 2.7, seesaw: 2.0, zipline: 2.2 });

/** The centre of a piece's picture (m from the launcher's foot): its turn and its arrow start there. */
export function pieceCentre(hello, p) {
  if (p.key === "seesaw") return [p.x + 2.4, (Number(p.h) || 0) + 0.9]; // its cup: the throw starts there
  if (setsHeight(hello, p.key)) return [p.x, p.h];
  const w = wreckOf(hello, p.key);
  if (w) return [p.x, (Number(p.h) || 0) + 0.5 * (Number(w.mk?.[0]?.h) || 1)];
  return [p.x, (Number(p.h) || 0) + ({ rollers: 0.55, ramp: 0.4, press: 0.7, pump: 0.9, wobbler: 0.6 }[p.key] ?? 0.25)];
}

/**
 * The push arrow of a piece: what it will do to him, drawn on its ghost and on the track while he
 * builds. {dx, dy} a unit direction, len (m) its drawn length (a stronger piece draws a longer one).
 */
export function pushArrow(hello, key, a, mk = 0) {
  const spec = specOf(hello, key);
  const t = turnOf(hello, key);
  const w = spec?.wreck || null;
  const deg = w ? Number(w.kick_deg) || 35 : t ? clampTurn(hello, key, a) : key === "rollers" || key === "press" || key === "conveyor" ? 0 : key === "balloons" ? 90 : key === "pump" ? 70 : key === "weight" ? -90 : 88;
  const r = (deg * Math.PI) / 180;
  if (w) {
    // A blast barrel's kick: its arrow grows with the kick of its strength
    const k = Number(w.kick?.[Math.max(0, Math.min(2, Number(mk) || 0))]) || 0;
    return { dx: Math.cos(r), dy: Math.sin(r), len: 1.2 + 0.07 * k };
  }
  const base = { kicker: 1.4, spring: 1.6, ramp: 1.6, fan: 2.4, tramp: 1.3, balloons: 1.6, rocket: 2.2, cannon: 2.2, rollers: 1.8, stretcher: 2.0, whirler: 2.2, pump: 1.8, press: 2.0, wobbler: 1.8, tube: 2.4, seesaw: 2.0, conveyor: 2.2, zipline: 2.0, weight: 1.2 }[key] ?? 1.5;
  const len = base * (1 + 0.3 * Math.max(0, Math.min(2, Number(mk) || 0)));
  if (!spec) return { dx: Math.cos(r), dy: Math.sin(r), len };
  return { dx: Math.cos(r), dy: Math.sin(r), len };
}

/** How many pieces he owns none of show in the tray (each opens its shelf in the Shop). */
export const SHOP_TILES = 2;

/**
 * The tray: one tile for each piece in the server's order. {key, name, does, count, used, left,
 * shop (he owns none: its tile opens the Shop), mk, strange, where}.
 */
export function trayModel(hello, scene) {
  const own = scene?.own || {};
  // (a place's own piece is not in "own" until he reaches the place: server/range_zones.py)
  const order = (Array.isArray(hello?.order) ? hello.order : MACHINE_FALLBACK.order).filter((k) => !scene?.own || k in own);
  const pieces = Array.isArray(scene?.pieces) ? scene.pieces : [];
  const tiles = order.map((key) => {
    const spec = specOf(hello, key) || {};
    const count = Math.max(0, Number(own[key]?.count) || 0);
    const used = pieces.filter((p) => p.key === key).length;
    return {
      key,
      name: String(spec.name || key),
      does: String(spec.does || ""),
      where: spec.where || "ground",
      strange: Boolean(spec.strange),
      mk: Math.max(0, Number(own[key]?.mk) || 0),
      count,
      used,
      left: Math.max(0, count - used),
      shop: count === 0,
      price: own[key]?.price == null ? null : Number(own[key].price),
    };
  });
  // The pieces he owns come first, in the server's order; then the next SHOP_TILES pieces that he can
  // buy, the cheapest first (the tray grows with him: no wall of pieces he cannot use yet)
  const mine = tiles.filter((t) => !t.shop);
  const shop = tiles
    .filter((t) => t.shop && t.price != null)
    .sort((a, b) => a.price - b.price)
    .slice(0, SHOP_TILES);
  const more = tiles.filter((t) => t.shop).length - shop.length;
  return { tiles: [...mine, ...shop], more, length: Number(scene?.length) || 60, ceiling: Number(scene?.ceiling) || 12, placed: pieces.length };
}

/** A length in plain words: "60 m", "1.5 km". */
export function lengthText(m) {
  const v = Number(m) || 0;
  if (v >= 1000) return `${+(v / 1000).toFixed(v % 1000 === 0 ? 0 : 1)} km`;
  return `${Math.round(v)} m`;
}

// ---- Wires (contraption-1) -----------------------------------------------------------------------
// The player drags a wire from a piece's red plug to another piece. When the first piece goes off, a
// spark runs along the wire and fires the other one. A piece with a wire into it waits for its spark.

const WIRE_FALLBACK = Object.freeze({ out: 3, max: 60, mps: 16, top: {}, sends: [], takes: [] });

export function wireRule(hello) {
  return { ...WIRE_FALLBACK, ...(hello?.wire || {}) };
}

/** True for a piece that has a plug (its spark goes along its wires). */
export function canSend(hello, key) {
  return wireRule(hello).sends.includes(key);
}

/** True for a piece that a wire may go into (it waits for its spark). */
export function canTake(hello, key) {
  return wireRule(hello).takes.includes(key);
}

/** Where a piece's wires meet it (its plug), in metres from the launcher's foot (server/machine.py wire_point). */
export function wirePoint(hello, p, mk = 0) {
  const h = Number(p.h) || 0;
  const w = wreckOf(hello, p.key);
  if (w) return [p.x, h + (Number(w.mk?.[clamp(Number(mk) || 0, 0, (w.mk?.length || 1) - 1)]?.h) || 1) + 0.15];
  const top = Number(wireRule(hello).top?.[p.key]);
  return [p.x, h + (Number.isFinite(top) ? top : 0.7)];
}

/** The piece whose plug is under a point (x, y), within ``tol`` metres, or null. */
export function plugAt(hello, pieces, mk, x, y, tol) {
  let best = null;
  let bestD = tol;
  for (const p of Array.isArray(pieces) ? pieces : []) {
    if (!canSend(hello, p.key)) continue;
    const [px, py] = wirePoint(hello, p, mk?.[p.key] || 0);
    const d = Math.hypot(px - x, py - y);
    if (d < bestD) {
      bestD = d;
      best = p;
    }
  }
  return best;
}

/** True when a wire may go from piece a to piece b (server/machine.py Machine.link). */
export function wireOk(hello, a, b, mk = {}) {
  if (!a || !b || a.id === b.id || !canSend(hello, a.key) || !canTake(hello, b.key)) return false;
  const to = Array.isArray(a.to) ? a.to : [];
  if (to.includes(b.id)) return true; // (a second time cuts it)
  if (to.length >= wireRule(hello).out) return false;
  const pa = wirePoint(hello, a, mk[a.key] || 0);
  const pb = wirePoint(hello, b, mk[b.key] || 0);
  return Math.hypot(pb[0] - pa[0], pb[1] - pa[1]) <= wireRule(hello).max;
}

/** The wires on the track: [{from, to, a: [x, y], b: [x, y]}]. */
export function wiresOf(hello, pieces, mk = {}) {
  const byId = new Map((Array.isArray(pieces) ? pieces : []).map((p) => [p.id, p]));
  const out = [];
  for (const p of byId.values()) {
    for (const t of Array.isArray(p.to) ? p.to : []) {
      const q = byId.get(t);
      if (!q) continue;
      out.push({ from: p.id, to: t, a: wirePoint(hello, p, mk[p.key] || 0), b: wirePoint(hello, q, mk[q.key] || 0) });
    }
  }
  return out;
}

/** A wire's sag: a point at s (0..1) along it. It hangs lower in its middle, more for a longer wire. */
export function wireAt(a, b, s) {
  const L = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const sag = Math.min(2.5, 0.12 * L + 0.25);
  return [a[0] + (b[0] - a[0]) * s, a[1] + (b[1] - a[1]) * s - 4 * sag * s * (1 - s)];
}
