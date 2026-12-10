/**
 * The toy box's rules in the page (pure, no DOM, no three.js): a node test reads them.
 *
 * The server owns the rules (server/toybox.py). The page uses the same rules to show at once
 * where a toy may stand (a ghost in the toy's colours, or red where it may not), before the
 * server says yes. The numbers come from HELLO.range.toybox and SCENE.range.toybox.
 */

/** The tray's order, and what each toy shows when the server sent no names (an old server). */
export const TOY_FALLBACK = Object.freeze({
  order: ["fan", "pad", "mattress", "spring", "balloons", "rocket"],
  toys: {
    fan: { name: "Fan", does: "Lifts him", where: "course", count: 1, half_x: 1.4 },
    pad: { name: "Bounce pad", does: "Throws him up and on", where: "course", count: 1, half_x: 0.62 },
    mattress: { name: "Mattress", does: "Soft landing", where: "course", count: 1, half_x: 1.4 },
    spring: { name: "Spring", does: "Kicks him straight up", where: "course", count: 1, half_x: 0.8 },
    balloons: { name: "Balloons", does: "Float him, then pop", where: "body", count: 0, half_x: 0 },
    rocket: { name: "Rocket", does: "F in the air: a blast", where: "body", count: 0, half_x: 0, spots: 2 },
  },
  gap_m: 0.1,
});

/** True when ``toy`` may stand at rig x ``x`` with these rules and the other placed toys. */
export function toyFits(box, rules, toy, x, others = []) {
  const spec = box?.toys?.[toy];
  if (!spec || spec.where !== "course" || !Number.isFinite(x) || !rules) return false;
  const h = Number(spec.half_x) || 0.5;
  const lo = x - h;
  const hi = x + h;
  if (lo < Number(rules.x_min) || hi > Number(rules.x_max)) return false;
  for (const [a, b] of rules.no_place || []) if (hi > a && lo < b) return false;
  const gap = Number(box.gap_m) || 0.1;
  for (const o of others) {
    const oh = Number(box.toys?.[o.toy]?.half_x) || 0.5;
    if (hi + gap > o.x - oh && lo - gap < o.x + oh) return false;
  }
  return true;
}

/** How many of ``toy`` the player can still use on this stage (its count less the placed and the strapped). */
export function toyLeft(box, build, toy) {
  const owned = Number(build?.owned?.[toy] ?? box?.toys?.[toy]?.count ?? 0);
  const placed = (build?.pieces || []).filter((p) => p.toy === toy).length;
  const packed = (build?.pack || []).filter((k) => k === toy).length;
  return Math.max(0, owned - placed - packed);
}

/** The spots that a toy takes of a stage's build (the cost of the toy; server/toybox.py TOY_SPOTS). */
export function toySpots(box, toy) {
  return Math.max(1, Number(box?.toys?.[toy]?.spots ?? TOY_FALLBACK.toys[toy]?.spots) || 1);
}

/** The tray's model: one tile for each toy, and the free spots of the build (the course and Boop). */
export function trayModel(box, build) {
  const order = box?.order || TOY_FALLBACK.order;
  const slots = Number(build?.slots) || 0;
  const used = [...(build?.pieces || []).map((p) => p.toy), ...(build?.pack || [])].reduce((n, k) => n + toySpots(box, k), 0);
  const tiles = order.map((key) => {
    const t = box?.toys?.[key] || TOY_FALLBACK.toys[key] || { name: key, does: "", where: "course" };
    const left = toyLeft(box, build, key);
    const onBody = t.where === "body";
    const packed = (build?.pack || []).includes(key);
    // None owned (a toy of the Toys shelf that he has not bought): the tile leads to the Shop
    const shop = Number(build?.owned?.[key] ?? t.count ?? 0) <= 0;
    return {
      key,
      name: t.name,
      does: t.does || "",
      where: t.where,
      left,
      packed,
      shop,
      spots: toySpots(box, key),
      // A toy needs its spots free and one left; a body toy that is on comes off with a click
      ok: !shop && (packed || (left > 0 && used + toySpots(box, key) <= slots)),
    };
  });
  return { slots, used, free: Math.max(0, slots - used), tiles, on: slots > 0 };
}

/**
 * The place for a toy that the pointer holds at rig x ``x``: the nearest x where it fits, within
 * ``snapM`` (a toy jumps over a thin no-place span to the floor next to it), else the pointer's x
 * with ok false. The x is kept to the millimetre, as the server keeps it.
 */
export function toySpot(box, rules, toy, x, others = [], snapM = 0.6) {
  const r = (v) => Math.round(v * 1000) / 1000;
  if (toyFits(box, rules, toy, r(x), others)) return { x: r(x), ok: true };
  for (let k = 1; k <= 24; k++) {
    const d = (snapM * k) / 24;
    for (const s of [-1, 1]) {
      const xx = r(x + s * d);
      if (toyFits(box, rules, toy, xx, others)) return { x: xx, ok: true };
    }
  }
  return { x: r(x), ok: false };
}

/** The placed toy under rig point (x, y), or null: a toy is a box of its half length and ``tall`` m. */
export function toyAt(box, pieces, x, y, tall = { fan: 0.9, pad: 0.9, mattress: 0.8 }) {
  let best = null;
  let bestD = Infinity;
  for (const p of pieces || []) {
    const h = (Number(box?.toys?.[p.toy]?.half_x) || 0.5) + 0.15;
    const top = tall[p.toy] ?? 0.9;
    if (Math.abs(x - p.x) > h || y < -0.3 || y > top + 0.3) continue;
    const d = Math.abs(x - p.x);
    if (d < bestD) {
      bestD = d;
      best = p;
    }
  }
  return best;
}

// ---- The same toys in the play room (server/toybox.py room_piece) ---------------------------

/** The room numbers of each toy when the server sent none (an old server): half the Range toy. */
const ROOM_FALLBACK = Object.freeze({
  fan: { kind: "fan", size: 1.4, power: 0.45 },
  pad: { kind: "pad", length: 0.65, power: 1.6 },
  mattress: { kind: "foam", length: 1.2, size: 0.5, soft: 0.26 },
  spring: { kind: "pad", length: 0.45, kick: 8 },
});
const SPRING_HEIGHT = 0.32; // server/toybox.py SPRING_HEIGHT_M (the plate's top on the Range)
const PAD_ANGLE = -0.5;
const PAD_LOW = 0.04;
/**
 * The room's fan and pad take the builder's size square and strength arrow (server/toybox.py
 * ROOM_TUNED); a fan's arrow also aims its air, up to ROOM_FAN_TILT from straight up. The size of
 * a pad scales the whole toy.
 */
export const ROOM_TUNED = Object.freeze(["fan", "pad"]);
export const ROOM_FAN_TILT = (60 * Math.PI) / 180;

/** The toy's own size of a room fan or pad (server/toybox.py ROOM_BASE_SIZE). */
export function roomBaseSize(box, toy) {
  if (toy === "fan") return Number(box?.toys?.fan?.room?.size) || ROOM_FALLBACK.fan.size;
  return 1;
}

/** How much bigger than its own size a room toy is (1 for a toy with no size handle). */
export function roomToyGrow(box, toy, size) {
  if (!ROOM_TUNED.includes(toy) || !(Number(size) > 0)) return 1;
  return Number(size) / roomBaseSize(box, toy);
}

/** The scale of a room toy against the same toy on the Range. */
export function roomScale(box) {
  return Number(box?.room_scale) || 0.5;
}

/** The half length (m) that a room toy takes on the floor (a tuned fan or pad: at its ``size``). */
export function roomToyHalf(box, toy, size = null) {
  const h = Number(box?.toys?.[toy]?.half_x ?? TOY_FALLBACK.toys[toy]?.half_x) || 0.5;
  return h * roomScale(box) * roomToyGrow(box, toy, size);
}

/**
 * The room piece of a toy that stands on the floor at x (the server's room_piece), or null.
 * ``room``: SCENE.room ({min, max}). A pad throws toward the middle of the room. ``tune``: the
 * player's {size, power, angle} of a fan or a pad (the caller keeps them in the room's limits).
 */
export function roomToySpec(box, toy, x, room, tune = null) {
  const spec = box?.toys?.[toy] || TOY_FALLBACK.toys[toy];
  if (!spec || spec.where !== "course" || !Number.isFinite(x) || !room?.min || !room?.max) return null;
  const rm = { ...(ROOM_FALLBACK[toy] || {}), ...(box?.toys?.[toy]?.room || {}) };
  const tuned = ROOM_TUNED.includes(toy);
  const lo = Number(room.min[0]);
  const hi = Number(room.max[0]);
  let size = tuned && Number(tune?.size) > 0 ? Number(tune.size) : tuned ? roomBaseSize(box, toy) : null;
  if (tuned) {
    // A tuned toy grows no wider than the room (server/toybox.py room_piece)
    const fit = (roomBaseSize(box, toy) * (0.5 * (hi - lo) - 0.02)) / roomToyHalf(box, toy);
    size = Math.min(size, Math.floor(fit * 1e4) / 1e4);
  }
  const power = tuned && Number(tune?.power) > 0 ? Number(tune.power) : Number(rm.power);
  const fy = Number(room.min[1]);
  const h = roomToyHalf(box, toy, size);
  if (hi - lo < 2 * h + 0.04) return null;
  const cx = Math.round(Math.min(hi - h - 0.02, Math.max(lo + h + 0.02, x)) * 1000) / 1000;
  const params = { toy };
  if (toy === "fan") {
    const a0 = Number(tune?.angle);
    const a = Number.isFinite(a0) ? Math.round(Math.max(-ROOM_FAN_TILT, Math.min(ROOM_FAN_TILT, a0)) * 10000) / 10000 : 0;
    return { kind: "fan", pos: [cx, fy], angle: a, length: 0.24, size, power, params };
  }
  if (toy === "pad") {
    const k = size / roomBaseSize(box, "pad");
    const L = Number(rm.length) * k;
    const side = cx <= 0.5 * (lo + hi) ? 1 : -1;
    const a = PAD_ANGLE * side;
    const dy = 0.5 * L * Math.sin(Math.abs(a));
    params.side = side;
    const y = Math.round((fy + PAD_LOW * k + dy) * 10000) / 10000;
    return { kind: "pad", pos: [cx, y], angle: a, length: Math.round(L * 10000) / 10000, size, power, params };
  }
  if (toy === "spring") {
    params.kick = Number(rm.kick);
    const y = Math.max(fy + 0.02, fy + SPRING_HEIGHT * roomScale(box) - 0.035);
    return { kind: "pad", pos: [cx, Math.round(y * 10000) / 10000], angle: 0, length: Number(rm.length), size: 1, power: 1, params };
  }
  if (toy === "mattress") {
    params.soft = Number(rm.soft);
    return { kind: "foam", pos: [cx, fy], angle: 0, length: Number(rm.length), size: rm.size, power: 1, params };
  }
  return null;
}

/** How many of ``toy`` the player can still put in the room (SCENE.room.toys): Infinity or 0. */
export function roomToyLeft(box, roomToys, toy) {
  // A toy that the player owns has no count in the room (server/room_build.py place_piece): the
  // room is for play. The Range keeps the owned count on each stage.
  const owned = Number(roomToys?.owned?.[toy] ?? box?.toys?.[toy]?.count ?? 0);
  return owned > 0 ? Infinity : 0;
}

/** The room toy under a room point q (its box on the floor), or null. ``pieces``: SCENE.pieces. */
export function roomToyAt(box, pieces, q, room, tall = { fan: 0.5, pad: 0.4, mattress: 0.45, spring: 0.3 }) {
  if (!q || !room?.min) return null;
  const fy = Number(room.min[1]);
  let best = null;
  let bestD = Infinity;
  for (const p of pieces || []) {
    const toy = p?.params?.toy;
    if (!toy || p.on === false) continue;
    const grow = roomToyGrow(box, toy, p.size);
    const h = roomToyHalf(box, toy, p.size);
    const dx = Math.abs(q[0] - p.pos[0]);
    if (dx > h || q[1] < fy - 0.05 || q[1] > fy + (tall[toy] || 0.5) * grow) continue;
    if (dx < bestD) {
      best = p;
      bestD = dx;
    }
  }
  return best;
}
