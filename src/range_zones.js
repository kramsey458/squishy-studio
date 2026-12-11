/**
 * The places along his track on the page (server/range_zones.py): Rooftown, Skip Lake, Thermal
 * Canyon, Magnet Junkyard, Storm Front and Cloud Reef. No three.js here: Node can run it.
 *
 * - ``makeZoneLayout``: the places and what stands in them, from HELLO.range.far.zones. The page
 *   keeps no copy of a number.
 * - ``clipBands``: the Far Field's ground bands with each place's own ground in its span.
 * - ``zoneNews``: the card's words after a run that reached a new place.
 */

function num(v, d = 0) {
  const n = Number(v);
  return Number.isFinite(n) ? n : d;
}

/** The places' layout, or null when the server sent none. All distances are metres from the launcher. */
export function makeZoneLayout(z) {
  if (!z || !Array.isArray(z.zones) || z.zones.length === 0) return null;
  const zones = z.zones.map((q) => ({
    id: String(q.id),
    name: String(q.name || q.id),
    x0: num(q.x0),
    x1: num(q.x1),
    ground: q.ground ? String(q.ground) : "", // ("": the Far Field's own bands stay under the place)
    piece: String(q.piece || ""),
    look: q.look || {},
  }));
  const list = (k) => (Array.isArray(z[k]) ? z[k].map((f) => ({ ...f })) : []);
  const boxes = list("boxes");
  const columns = list("columns");
  const lines = list("lines");
  const magnets = list("magnets");
  const crushers = list("crushers");
  const rods = list("rods");
  const clouds = list("clouds");
  const props = list("props");
  function zoneAt(d) {
    for (const q of zones) if (d >= q.x0 && d < q.x1) return q;
    return null;
  }
  /** The first place past ``d`` that is not in ``seen`` (a Set or an array), or null. */
  function nextUnseen(d, seen) {
    const has = (id) => (seen instanceof Set ? seen.has(id) : Array.isArray(seen) && seen.includes(id));
    for (const q of zones) if (q.x1 > d && !has(q.id)) return q;
    return null;
  }
  const smash = z.smash && Array.isArray(z.smash.houses) ? z.smash : null; // the world that breaks (server/range_smash.py)
  return { zones, boxes, columns, lines, magnets, crushers, rods, clouds, props, smash, zoneAt, nextUnseen, byId: (id) => zones.find((q) => q.id === id) || null };
}

/**
 * The bands in [a, b] with the places cut out of them, and each place's ground as its own band
 * (the lake is one long pond). ``bands``: {kind, x0, x1, lap} rows (range_far.js bandsBetween).
 */
export function clipBands(bands, zones, a, b) {
  const own = (zones || []).filter((q) => q.ground); // (only a place with its own ground covers the bands)
  if (own.length === 0) return bands;
  const out = [];
  for (const bd of bands) {
    let parts = [[bd.x0, bd.x1]];
    for (const q of own) {
      const next = [];
      for (const [p0, p1] of parts) {
        if (q.x1 <= p0 || q.x0 >= p1) next.push([p0, p1]);
        else {
          if (q.x0 > p0) next.push([p0, q.x0]);
          if (q.x1 < p1) next.push([q.x1, p1]);
        }
      }
      parts = next;
    }
    for (const [p0, p1] of parts) if (p1 - p0 > 0.01) out.push({ ...bd, x0: p0, x1: p1 });
  }
  for (const q of own) {
    if (q.x1 >= a && q.x0 <= b) out.push({ kind: q.ground, x0: q.x0, x1: q.x1, lap: -1, zone: q.id });
  }
  return out;
}

/**
 * The card's words for a run: the places that he reached for the first time and the pieces that
 * they opened, else the next place out there (by its distance only: what it is stays to be seen).
 * ``pieceName``: key -> the piece's name. Returns "" when there is nothing to say.
 */
export function zoneNews(layout, fresh, seen, distM, pieceName) {
  if (!layout) return "";
  const got = (fresh || []).map((id) => layout.byId(id)).filter(Boolean);
  if (got.length) {
    const all = got.map((q) => q.name);
    const names = all.length > 1 ? `${all.slice(0, -1).join(", ")} and ${all[all.length - 1]}` : all[0];
    const pieces = got.map((q) => pieceName(q.piece)).filter(Boolean);
    return ` New place: ${names}!` + (pieces.length ? ` New in the Shop: ${pieces.join(", ")}.` : "");
  }
  const nx = layout.nextUnseen(0, seen || []);
  if (nx && distM > 0.4 * nx.x0) return ` Something is out there at ${fmtM(nx.x0)}.`;
  return "";
}

/**
 * The card's words for the set pieces that came down in a run (server/range_smash.py
 * WorldSmash.end): "The Water tower came down! The street is flooded."
 */
export function smashNews(downs) {
  if (!Array.isArray(downs) || downs.length === 0) return "";
  return downs.map((q) => ` The ${q.name} came down! ${q.says || ""}`.trimEnd()).join("");
}

function fmtM(m) {
  return m >= 1000 ? `${Math.round(m / 100) / 10} km` : `${Math.round(m)} m`;
}
