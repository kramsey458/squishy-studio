/**
 * The toy box's rules in the page (pure, no DOM, no three.js): a node test reads them.
 *
 * The server owns the rules (server/toybox.py). The page uses the same rules to show at once
 * where a toy may stand (a ghost in the toy's colours, or red where it may not), before the
 * server says yes. The numbers come from HELLO.range.toybox and SCENE.range.toybox.
 */

/** The tray's order, and what each toy shows when the server sent no names (an old server). */
export const TOY_FALLBACK = Object.freeze({
  order: ["fan", "pad", "mattress"],
  toys: {
    fan: { name: "Fan", does: "Lifts him", where: "course", count: 2, half_x: 1.4 },
    pad: { name: "Bounce pad", does: "Throws him up and on", where: "course", count: 2, half_x: 0.62 },
    mattress: { name: "Mattress", does: "Soft landing", where: "course", count: 2, half_x: 1.4 },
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

/** The tray's model: one tile for each toy, and the free spots on the course. */
export function trayModel(box, build) {
  const order = box?.order || TOY_FALLBACK.order;
  const slots = Number(build?.slots) || 0;
  const used = (build?.pieces || []).length;
  const tiles = order.map((key) => {
    const t = box?.toys?.[key] || TOY_FALLBACK.toys[key] || { name: key, does: "", where: "course" };
    const left = toyLeft(box, build, key);
    const onBody = t.where === "body";
    const packed = (build?.pack || []).includes(key);
    return {
      key,
      name: t.name,
      does: t.does || "",
      where: t.where,
      left,
      packed,
      // A course toy needs a free spot and one left; a body toy is strapped on or off
      ok: onBody ? packed || left > 0 : left > 0 && used < slots,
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
