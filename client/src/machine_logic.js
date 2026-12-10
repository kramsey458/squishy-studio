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
  order: ["kicker", "spring", "ramp", "fan", "tramp", "balloons", "rocket", "cannon", "rollers", "stretcher", "whirler"],
  pieces: {},
  track: [[60, 12]],
  build_from: 2.5,
  air_min_h: 1.6,
  gap: 0.2,
  air_gap: 2.2,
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
  const hx = Number(spec.half_x) || 0;
  const from = Number(hello.build_from) || 2.5;
  if (x - hx < from || x + hx > Number(scene.length)) return false;
  const pieces = Array.isArray(scene.pieces) ? scene.pieces : [];
  if (spec.where === "air") {
    if (h < Number(hello.air_min_h) || h > Number(scene.ceiling)) return false;
    for (const p of pieces) {
      if (p.id === skip || !isAir(hello, p.key)) continue;
      const ph = Number(specOf(hello, p.key)?.half_x) || 0;
      if (Math.hypot(p.x - x, p.h - h) < Number(hello.air_gap) + 0.5 * (hx + ph)) return false;
    }
    return true;
  }
  const gap = Number(hello.gap) || 0;
  for (const p of pieces) {
    if (p.id === skip || isAir(hello, p.key)) continue;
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
  const sx = snap(clamp(x, from + hx, Math.max(from + hx, len - hx)));
  let sh = 0;
  if (spec.where === "air") sh = snap(clamp(y, Number(hello.air_min_h) || 1.6, Math.max(Number(hello.air_min_h) || 1.6, Number(scene.ceiling) || 12)));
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
    } else {
      const top = p.key === "fan" ? 1.2 : p.key === "rollers" ? 1.6 : 1.3;
      if (Math.abs(x - p.x) > hx + 0.25 || y < -0.4 || y > top) continue;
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
export const HANDLE_R = Object.freeze({ kicker: 1.5, ramp: 2.0, rocket: 1.6, cannon: 1.9, stretcher: 1.8, whirler: 3.2 });

/** The centre of a piece's picture (m from the launcher's foot): its turn and its arrow start there. */
export function pieceCentre(hello, p) {
  if (isAir(hello, p.key)) return [p.x, p.h];
  return [p.x, p.key === "rollers" ? 0.55 : p.key === "ramp" ? 0.4 : 0.25];
}

/**
 * The push arrow of a piece: what it will do to him, drawn on its ghost and on the track while he
 * builds. {dx, dy} a unit direction, len (m) its drawn length (a stronger piece draws a longer one).
 */
export function pushArrow(hello, key, a, mk = 0) {
  const spec = specOf(hello, key);
  const t = turnOf(hello, key);
  const deg = t ? clampTurn(hello, key, a) : key === "rollers" ? 0 : key === "balloons" ? 90 : 88;
  const r = (deg * Math.PI) / 180;
  const base = { kicker: 1.4, spring: 1.6, ramp: 1.6, fan: 2.4, tramp: 1.3, balloons: 1.6, rocket: 2.2, cannon: 2.2, rollers: 1.8, stretcher: 2.0, whirler: 2.2 }[key] ?? 1.5;
  const len = base * (1 + 0.3 * Math.max(0, Math.min(2, Number(mk) || 0)));
  if (!spec) return { dx: Math.cos(r), dy: Math.sin(r), len };
  return { dx: Math.cos(r), dy: Math.sin(r), len };
}

/**
 * The tray: one tile for each piece in the server's order. {key, name, does, count, used, left,
 * shop (he owns none: its tile opens the Shop), mk, strange, where}.
 */
export function trayModel(hello, scene) {
  const order = Array.isArray(hello?.order) ? hello.order : MACHINE_FALLBACK.order;
  const own = scene?.own || {};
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
    };
  });
  // The pieces he owns come first, in the server's order; the ones in the Shop after them
  const mine = tiles.filter((t) => !t.shop);
  const shop = tiles.filter((t) => t.shop);
  return { tiles: [...mine, ...shop], length: Number(scene?.length) || 60, ceiling: Number(scene?.ceiling) || 12, placed: pieces.length };
}

/** A length in plain words: "60 m", "1.5 km". */
export function lengthText(m) {
  const v = Number(m) || 0;
  if (v >= 1000) return `${+(v / 1000).toFixed(v % 1000 === 0 ? 0 : 1)} km`;
  return `${Math.round(v)} m`;
}
