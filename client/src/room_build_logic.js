/**
 * The room builder of the play room: pure logic (docs/PROTOCOL.md section 11).
 *
 * The server owns the shapes of the pieces (SCENE.room.kinds: half thickness r
 * and the length range of each kind). This module turns mouse gestures into
 * commands, finds the piece under the pointer, and reads and writes the save.
 * No DOM, no three.js. Units: metres and radians. A piece lies in the x-y
 * plane: centre (x, y), axis u = (cos a, sin a), face n = (-sin a, cos a).
 */

/**
 * The builder's pieces in tray order (PIECES), with the words of the tray and of the hint line.
 * The fan, the bounce pad, the mattress and the spring come from the toy box (TOYS,
 * client/src/toybox.js): one of each in the bar (2026-12-08). A builder fan or pad of an old save
 * still loads as it was, with its handles.
 */
export const PIECE_UI = Object.freeze([
  {
    kind: "plank",
    label: "Plank",
    icon: "plank",
    hint: "Drag to draw a plank. Click to drop a short one.",
  },
  {
    kind: "peg",
    label: "Peg",
    icon: "peg",
    hint: "Click to put a peg in the wall.",
  },
  {
    kind: "spikes",
    label: "Spikes",
    icon: "spikes",
    hint: "Drag to draw a spike board. It grabs Boop for a moment.",
  },
]);

/** Kinds that the player draws as a segment (length and angle from the drag). */
export const SEGMENT_KINDS = new Set(["plank", "spikes", "pad"]);

/** The hint while the Build tool is on and the player points at a piece. */
export const EDIT_HINT = "Drag a piece to move it. Right-click a piece to remove it.";
/** The hint on a selected piece: its handles (a fan and a pad have a strength arrow). */
export const SIZE_HINT = "Drag the square to make it bigger or smaller.";
export const POWER_HINT = "Drag the arrow tip: longer is stronger.";

/**
 * Size and strength of a piece (SCENE.room.tune gives the server's limits). Both are scale
 * factors; 1 is the piece of before. These are the stand-in's limits for an old server.
 */
export const FALLBACK_TUNE = Object.freeze({
  size: [0.5, 6],
  power: { fan: [0.05, 150], pad: [0.1, 4] },
  fan: { reach: 2.6, mouth_w: 0.16, spread: 0.12 },
});
/** The kinds with a strength. */
export const POWER_KINDS = new Set(["fan", "pad"]);
/** The size grip: this gap (m) outside the edge, and this much farther (m) per e-fold of size. */
export const SIZE_GRIP_GAP = 0.03;
export const SIZE_GRIP_PER_E = 0.06;
/** The size grip sits this far (m) past the far end of the piece, at its top corner. */
export const SIZE_GRIP_ALONG = 0.05;
/** The strength arrow: its length at the weakest (m) past the face, and this much more (m) per e-fold. */
export const POWER_ARROW = Object.freeze({ fan: { base: 0.12, perE: 0.07 }, pad: { base: 0.08, perE: 0.07 } });
/** Handle ids of handlePoints: the two ends, the size grip, the strength tip (a fan: its tip is 1). */
export const HANDLE = Object.freeze({ END0: 0, END1: 1, SIZE: 2, POWER: 3 });

/** Width steps (times the start room) and height steps of the room size control. */
export const WIDTH_FACTORS = Object.freeze([1, 2, 4, 8]);
export const HEIGHT_FACTORS = Object.freeze([1, 2, 3]);

/** Shapes the client uses before SCENE gives the server's (same numbers as server/room_build.py). */
export const FALLBACK_KINDS = Object.freeze({
  plank: { r: 0.025, lo: 0.12, hi: 4.0, d: 0.6 },
  peg: { r: 0.035, lo: 0.0, hi: 0.0, d: 0.0 },
  spikes: { r: 0.045, lo: 0.12, hi: 3.0, d: 0.5 },
  pad: { r: 0.035, lo: 0.15, hi: 2.0, d: 0.4 },
  fan: { r: 0.07, lo: 0.24, hi: 0.24, d: 0.24 },
});

/** A drag shorter than this (m) is a click: the piece gets its default length. */
export const CLICK_DRAG_M = 0.06;
/** A drawn segment within this angle (rad) of level or upright snaps to it. */
export const SNAP_RAD = (4 * Math.PI) / 180;
/** With Shift, angles snap to steps of this size (rad). */
export const SHIFT_STEP_RAD = Math.PI / 12;

export const SAVE_KEY = "squishy.roomBuild.v1";

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function finite(v) {
  return typeof v === "number" && Number.isFinite(v);
}

/** The size and strength limits of SCENE.room.tune, or the fallbacks. */
export function tuneLimits(tune) {
  const size = Array.isArray(tune?.size) && tune.size.length === 2 ? tune.size : FALLBACK_TUNE.size;
  const power = {};
  for (const k of POWER_KINDS) {
    const v = tune?.power?.[k];
    power[k] = Array.isArray(v) && v.length === 2 ? v : FALLBACK_TUNE.power[k];
  }
  return { size, power, fan: { ...FALLBACK_TUNE.fan, ...(tune?.fan || {}) } };
}

/** The size of a piece (1 when it has none). */
export function pieceSize(p) {
  return finite(p?.size) && p.size > 0 ? p.size : 1;
}

/** The strength of a piece (1 when it has none). */
export function piecePower(p) {
  return finite(p?.power) && p.power > 0 ? p.power : 1;
}

/** Half thickness (a peg, a fan: radius) of a piece at its size. */
export function pieceRadius(p, kinds = FALLBACK_KINDS) {
  const spec = kinds[p.kind] || FALLBACK_KINDS[p.kind] || FALLBACK_KINDS.plank;
  return spec.r * pieceSize(p);
}

/** Half length of a piece at its size (a segment: its length sets it; a fan grows with its size). */
export function pieceHalfLength(p) {
  const hl = (p.length || 0) * 0.5;
  return SEGMENT_KINDS.has(p.kind) ? hl : hl * pieceSize(p);
}

/** How far the size grip is from the piece's axis at size s. */
function gripDistance(r0, s, sLo) {
  return r0 * s + SIZE_GRIP_GAP + SIZE_GRIP_PER_E * Math.log(s / sLo);
}

/** How far the strength tip is past the face at strength pw. */
function arrowLength(kind, pw, pLo) {
  const a = POWER_ARROW[kind] || POWER_ARROW.pad;
  return a.base + a.perE * Math.log(pw / pLo);
}

/** Round to 4 decimals (the server stores the same precision). */
function r4(v) {
  return Math.round(v * 1e4) / 1e4;
}

/** An angle in (-pi/2, pi/2]: a segment has no front and back end. */
export function segmentAngle(a) {
  let x = a;
  while (x > Math.PI / 2) x -= Math.PI;
  while (x <= -Math.PI / 2) x += Math.PI;
  return x;
}

/** Snap an angle: always to level and upright within SNAP_RAD, with Shift to 15 degree steps. */
export function snapAngle(a, shift = false) {
  if (shift) return Math.round(a / SHIFT_STEP_RAD) * SHIFT_STEP_RAD;
  for (const t of [0, Math.PI / 2, -Math.PI / 2, Math.PI, -Math.PI]) {
    if (Math.abs(a - t) < SNAP_RAD) return t;
  }
  return a;
}

/**
 * The piece that a press at `start` and a release at `end` makes.
 * Segment kinds: the drag is the piece (from start to end), a click gives the
 * default length, level. A peg sits at the end point. A fan sits at the start
 * point and blows along the drag (a click: it blows up).
 * @param {string} kind
 * @param {number[]} start [x, y]
 * @param {number[]} end [x, y]
 * @param {Record<string, any>} kinds SCENE.room.kinds (or FALLBACK_KINDS)
 * @param {{shift?: boolean}} [opts]
 * @returns {{kind:string, pos:number[], angle:number, length:number}}
 */
export function pieceFromDrag(kind, start, end, kinds = FALLBACK_KINDS, opts = {}) {
  const spec = kinds[kind] || FALLBACK_KINDS[kind] || FALLBACK_KINDS.plank;
  const dx = end[0] - start[0];
  const dy = end[1] - start[1];
  const dist = Math.hypot(dx, dy);
  if (kind === "peg") {
    return { kind, pos: [r4(end[0]), r4(end[1])], angle: 0, length: 0 };
  }
  if (kind === "fan") {
    const angle = dist < CLICK_DRAG_M ? 0 : snapAngle(Math.atan2(-dx, dy), Boolean(opts.shift));
    return { kind, pos: [r4(start[0]), r4(start[1])], angle: r4(angle), length: spec.d };
  }
  if (dist < CLICK_DRAG_M) {
    return { kind, pos: [r4(start[0]), r4(start[1])], angle: 0, length: spec.d };
  }
  const angle = segmentAngle(snapAngle(Math.atan2(dy, dx), Boolean(opts.shift)));
  const length = clamp(dist, spec.lo, spec.hi);
  // The press point stays where the player put it: the piece grows from there.
  const sx = dist > 1e-9 ? dx / dist : 1;
  const sy = dist > 1e-9 ? dy / dist : 0;
  const ux = Math.cos(angle) * Math.sign(Math.cos(angle) * sx + Math.sin(angle) * sy || 1);
  const uy = Math.sin(angle) * Math.sign(Math.cos(angle) * sx + Math.sin(angle) * sy || 1);
  const cx = start[0] + ux * length * 0.5;
  const cy = start[1] + uy * length * 0.5;
  return { kind, pos: [r4(cx), r4(cy)], angle: r4(angle), length: r4(length) };
}

/** The two end points of a piece (a peg: its centre twice). */
export function pieceEnds(p) {
  const hl = (p.length || 0) * 0.5;
  const c = Math.cos(p.angle || 0);
  const s = Math.sin(p.angle || 0);
  return [
    [p.pos[0] - c * hl, p.pos[1] - s * hl],
    [p.pos[0] + c * hl, p.pos[1] + s * hl],
  ];
}

/** Distance (m) from point q to the surface of piece p (negative inside). */
export function distanceToPiece(p, q, kinds = FALLBACK_KINDS) {
  const r = pieceRadius(p, kinds);
  const hl = pieceHalfLength(p);
  const c = Math.cos(p.angle || 0);
  const s = Math.sin(p.angle || 0);
  const rx = q[0] - p.pos[0];
  const ry = q[1] - p.pos[1];
  const a = rx * c + ry * s;
  const b = -rx * s + ry * c;
  const da = a - clamp(a, -hl, hl);
  return Math.hypot(da, b) - r;
}

/**
 * The piece under a point: the nearest one within `tolM` of its surface.
 * @returns {null | object} the piece
 */
export function pieceAt(pieces, q, tolM, kinds = FALLBACK_KINDS) {
  let best = null;
  let bestD = Infinity;
  for (const p of pieces || []) {
    if (!p || p.on === false) continue;
    const d = distanceToPiece(p, q, kinds);
    if (d <= tolM && d < bestD) {
      best = p;
      bestD = d;
    }
  }
  return best;
}

/**
 * The handle of a selected piece under a point (an id of HANDLE), or -1: 0 or 1 for the
 * ends of a segment, 1 for the aim and strength tip of a fan, 2 for the size grip, 3 for
 * the strength tip of a pad.
 */
export function handleAt(p, q, tolM, kinds = FALLBACK_KINDS, tune = null, room = null) {
  if (!p) return -1;
  const hs = handlePoints(p, kinds, tune, room);
  let best = -1;
  let bestD = tolM;
  hs.forEach((h, i) => {
    if (!h) return;
    const d = Math.hypot(q[0] - h[0], q[1] - h[1]);
    if (d <= bestD) {
      best = i;
      bestD = d;
    }
  });
  return best;
}

/**
 * Where the handles of a selected piece are drawn, by HANDLE id (null: none):
 * [end 0, end 1, size grip, strength tip]. A segment has its two ends; a fan has its aim
 * and strength tip in place 1 (the tip of its arrow: the arrow shows where the air goes
 * and how strong it is). Every piece has the size grip, a square at its top corner just
 * past its far end: it moves out from the face as the piece grows. With `room`, a grip
 * that would be outside the room goes to the other face. A pad has its strength tip in
 * place 3.
 */
export function handlePoints(p, kinds = FALLBACK_KINDS, tune = null, room = null) {
  const toy = p?.params?.toy;
  if (toy) {
    // A toy of the toy box stands on the floor: no end handles. The fan and the pad have the size
    // square and the strength arrow (the fan's arrow also aims it). The other toys have none.
    if (toy !== "fan" && toy !== "pad") return [null, null, null, null];
    const all = handlePoints({ ...p, params: null }, kinds, tune, room);
    return toy === "fan" ? [null, all[1], all[2], null] : [null, null, all[2], all[3]];
  }
  const out = [null, null, sizeGripPoint(p, kinds, tune, room), null];
  const lim = tuneLimits(tune);
  const a = p.angle || 0;
  const nx = -Math.sin(a);
  const ny = Math.cos(a);
  const r = pieceRadius(p, kinds);
  if (SEGMENT_KINDS.has(p.kind)) {
    const [e0, e1] = pieceEnds(p);
    out[0] = e0;
    out[1] = e1;
  }
  if (POWER_KINDS.has(p.kind)) {
    const pw = piecePower(p);
    const d = r + arrowLength(p.kind, pw, lim.power[p.kind][0]);
    const tip = [p.pos[0] + nx * d, p.pos[1] + ny * d];
    if (p.kind === "fan") out[1] = tip;
    else out[3] = tip;
  }
  return out;
}

/** Where the size grip of piece p is (see handlePoints). */
export function sizeGripPoint(p, kinds = FALLBACK_KINDS, tune = null, room = null) {
  const lim = tuneLimits(tune);
  const a = p.angle || 0;
  const ux = Math.cos(a);
  const uy = Math.sin(a);
  const nx = -uy;
  const ny = ux;
  const r0 = (kinds[p.kind] || FALLBACK_KINDS[p.kind] || FALLBACK_KINDS.plank).r;
  const dg = gripDistance(r0, pieceSize(p), lim.size[0]);
  const along = pieceHalfLength(p) + SIZE_GRIP_ALONG;
  const at = (side) => [p.pos[0] + ux * along + nx * dg * side, p.pos[1] + uy * along + ny * dg * side];
  let g = at(1);
  if (room && Array.isArray(room.min) && Array.isArray(room.max)) {
    const inside = (q) =>
      q[0] > room.min[0] + 0.02 && q[0] < room.max[0] - 0.02 && q[1] > room.min[1] + 0.02 && q[1] < room.max[1] - 0.02;
    if (!inside(g) && inside(at(-1))) g = at(-1);
  }
  return g;
}

/** The size that puts the size grip of piece p nearest to point q (its distance from the axis). */
export function sizeFromGrip(p, q, kinds = FALLBACK_KINDS, tune = null) {
  const lim = tuneLimits(tune);
  const [lo, hi] = lim.size;
  const a = p.angle || 0;
  const nx = -Math.sin(a);
  const ny = Math.cos(a);
  const r0 = (kinds[p.kind] || FALLBACK_KINDS[p.kind] || FALLBACK_KINDS.plank).r;
  const dist = Math.abs((q[0] - p.pos[0]) * nx + (q[1] - p.pos[1]) * ny);
  if (dist <= gripDistance(r0, lo, lo)) return lo;
  if (dist >= gripDistance(r0, hi, lo)) return hi;
  let a0 = lo;
  let b0 = hi;
  for (let i = 0; i < 40; i++) {
    const m = 0.5 * (a0 + b0);
    if (gripDistance(r0, m, lo) < dist) a0 = m;
    else b0 = m;
  }
  return Math.round(0.5 * (a0 + b0) * 100) / 100;
}

/** The strength that puts the strength tip of piece p at distance `d` past its face. */
function powerFromArrow(p, d, tune) {
  const lim = tuneLimits(tune);
  const [lo, hi] = lim.power[p.kind] || [1, 1];
  const arrow = POWER_ARROW[p.kind] || POWER_ARROW.pad;
  const pw = lo * Math.exp((d - arrow.base) / arrow.perE);
  const c = clamp(pw, lo, hi);
  // Two significant digits: a dial, not a number field
  const mag = Math.pow(10, Math.floor(Math.log10(c)) - 1);
  return clamp(Math.round(c / mag) * mag, lo, hi);
}

/**
 * Drag handle `i` of piece `p` to point q. A segment end moves and the other end
 * stays. A fan turns to aim its air at q.
 * @returns {{pos:number[], angle:number, length:number}}
 */
export function dragHandle(p, i, q, kinds = FALLBACK_KINDS, opts = {}) {
  const tune = opts.tune || null;
  if (i === HANDLE.SIZE) {
    return { pos: p.pos.slice(), angle: p.angle, length: p.length, size: sizeFromGrip(p, q, kinds, tune) };
  }
  if (p.kind === "fan" && i === HANDLE.END1) {
    // The fan's arrow: its direction aims the air, its length sets the strength.
    const dx = q[0] - p.pos[0];
    const dy = q[1] - p.pos[1];
    const dist = Math.hypot(dx, dy);
    const angle = dist < 1e-6 ? p.angle : snapAngle(Math.atan2(-dx, dy), Boolean(opts.shift));
    const power = powerFromArrow(p, dist - pieceRadius(p, kinds), tune);
    return { pos: p.pos.slice(), angle: r4(angle), length: p.length, power };
  }
  if (i === HANDLE.POWER && POWER_KINDS.has(p.kind)) {
    // A pad's arrow stays square to its face: only its length counts.
    const a = p.angle || 0;
    const along = (q[0] - p.pos[0]) * -Math.sin(a) + (q[1] - p.pos[1]) * Math.cos(a);
    const power = powerFromArrow(p, along - pieceRadius(p, kinds), tune);
    return { pos: p.pos.slice(), angle: p.angle, length: p.length, power };
  }
  const ends = pieceEnds(p);
  const fixed = ends[i === 0 ? 1 : 0];
  const made = pieceFromDrag(p.kind, fixed, q, kinds, opts);
  if (Math.hypot(q[0] - fixed[0], q[1] - fixed[1]) < CLICK_DRAG_M) {
    return { pos: p.pos.slice(), angle: p.angle, length: p.length };
  }
  return { pos: made.pos, angle: made.angle, length: made.length };
}

/** A position held inside the room box (with a small margin, as the server does). */
export function clampToRoom(q, room) {
  if (!room || !Array.isArray(room.min) || !Array.isArray(room.max)) return q.slice();
  return [clamp(q[0], room.min[0] + 0.02, room.max[0] - 0.02), clamp(q[1], room.min[1] + 0.02, room.max[1] - 0.02)];
}

/**
 * The width and height steps of the room size control.
 * @param {number} startW the width of the start room (HELLO.room)
 * @param {number} startH
 * @param {number} maxW SCENE.room.max_width
 * @param {number} maxH SCENE.room.max_height
 */
export function sizeSteps(startW, startH, maxW, maxH) {
  const w = [];
  for (const f of WIDTH_FACTORS) {
    const v = Math.round(startW * f * 100) / 100;
    if (v <= maxW + 1e-6) w.push({ factor: f, value: v });
  }
  const h = [];
  for (const f of HEIGHT_FACTORS) {
    const v = Math.round(startH * f * 100) / 100;
    if (v <= maxH + 1e-6) h.push({ factor: f, value: v });
  }
  return { widths: w, heights: h };
}

/** The step nearest to a value (for the highlight of the control). */
export function nearestStep(steps, value) {
  let best = steps[0] || null;
  for (const s of steps) {
    if (Math.abs(s.value - value) < Math.abs(best.value - value)) best = s;
  }
  return best;
}

/**
 * What the page keeps in localStorage from SCENE: the room size and the pieces.
 * @param {{room?: any, pieces?: any[]}} scene
 */
export function buildSaveFromScene(scene) {
  if (!scene || !scene.room || !Array.isArray(scene.room.min) || !Array.isArray(scene.room.max)) return null;
  const room = {
    width: r4(scene.room.max[0] - scene.room.min[0]),
    height: r4(scene.room.max[1] - scene.room.min[1]),
  };
  const pieces = [];
  for (const p of scene.pieces || []) {
    if (!p || typeof p.kind !== "string" || !Array.isArray(p.pos)) continue;
    const out = { kind: p.kind, pos: [p.pos[0], p.pos[1]], angle: p.angle || 0, length: p.length || 0 };
    // Size and strength only when they are not 1: a save of before reads the same (v 1).
    if (finite(p.size) && Math.abs(p.size - 1) > 1e-6) out.size = p.size;
    if (finite(p.power) && Math.abs(p.power - 1) > 1e-6) out.power = p.power;
    // A toy of the toy box keeps its name: it stands again on the floor (server/toybox.py). A fan
    // and a pad keep their size and strength also at 1 (a toy's own size is not 1).
    if (typeof p.params?.toy === "string") {
      out.params = { toy: p.params.toy };
      if (finite(p.size) && p.size > 0) out.size = p.size;
      if (finite(p.power) && p.power > 0) out.power = p.power;
    }
    pieces.push(out);
  }
  return { v: 1, room, pieces };
}

/**
 * Read a save. Returns the `restore_build` arguments, or null for a broken or empty save.
 * @param {string | null} raw
 */
export function parseSave(raw) {
  if (typeof raw !== "string" || !raw) return null;
  let data;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!data || typeof data !== "object" || data.v !== 1) return null;
  const out = { room: null, pieces: [] };
  if (data.room && finite(data.room.width) && finite(data.room.height)) {
    out.room = { width: data.room.width, height: data.room.height };
  }
  if (Array.isArray(data.pieces)) {
    for (const p of data.pieces.slice(0, 1000)) {
      if (!p || typeof p.kind !== "string" || !Array.isArray(p.pos) || p.pos.length !== 2) continue;
      if (!finite(p.pos[0]) || !finite(p.pos[1])) continue;
      const piece = {
        kind: p.kind,
        pos: [p.pos[0], p.pos[1]],
        angle: finite(p.angle) ? p.angle : 0,
        length: finite(p.length) ? p.length : 0,
      };
      if (finite(p.size) && p.size > 0) piece.size = p.size;
      if (finite(p.power) && p.power > 0) piece.power = p.power;
      if (typeof p.params?.toy === "string" && p.params.toy.length <= 32) piece.params = { toy: p.params.toy };
      out.pieces.push(piece);
    }
  }
  if (!out.room && out.pieces.length === 0) return null;
  return out;
}

/** True if a save holds nothing more than the start room (nothing to restore). */
export function isEmptySave(save, startW, startH) {
  if (!save) return true;
  const sameRoom =
    !save.room || (Math.abs(save.room.width - startW) < 0.005 && Math.abs(save.room.height - startH) < 0.005);
  return sameRoom && save.pieces.length === 0;
}
