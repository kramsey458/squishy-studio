/**
 * The read-out of a run on the run card: WHAT was hurt, WHERE and WHY, as facts.
 *
 * The owner (2026-12-09): "if things fail boop gets hurt it should be VERY clear and obvious whats
 * happening", and then: "just have it be a info panel the player can determine how to proceed with
 * the info". So the read-out shows facts and gives no advice: the player picks his own way.
 *
 * It reads one record: SCENE.range.last_run.hurt (server/range_readout.py). Each number on the
 * panel is a number of that record, or of the stage's own data (HELLO.range.levels). This module
 * makes the model of the panel. It has no DOM: a node test can read it
 * (tests/e2e/test_hurt_readout.mjs). client/src/hurt_readout_view.js draws it.
 *
 * What the player sees:
 * - a hurt run (a knock-out or a lost limb): a figure of Boop with each part in the colour of its
 *   load, the gear that he wore on it, and up to three rows (each part that gave out, then each part
 *   that came near its limit): the part, what it hit, his speed into it, the load against the part's
 *   limit, and the part's cover;
 * - a miss (no hurt): one row of the facts of the miss (the goal's picture, what happened in one
 *   line, and a bar on one scale: his hit against the goal's need, or how far he came against
 *   where the goal stands), and a strip of the course with his path, the goal, and the gap or the place
 *   where he went past it;
 * - a clean clear: nothing, or only the small figure when a part came near its limit.
 * No text and no number goes over the play space: all of it is on the card.
 */

/** The bands of a whole part (the game's own steps: the part warms from 0.5 of its limit, the gear sparks from 0.75: server/range_world.py LOAD_STEPS, docs/RANGE.md section 8). */
export const READOUT = Object.freeze({
  bruisedFrom: 0.5,
  nearFrom: 0.75,
  barMax: 1.5, // the load bar ends at 150 % of the limit; the limit's mark stands at 2/3 of the bar
  rowsMax: 3,
  rowsFrom: 0.75, // a whole part gets a row only when it came near its limit (the figure shows the rest)
  clearFigureFrom: 0.75, // a clear shows the small figure only when a part came near its limit
});

/** The parts in the order of the asset (server/range_levels.py PARTS). */
export const PARTS = Object.freeze(["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"]);
export const CORE = Object.freeze(new Set(["head", "torso", "pelvis"]));

export const PART_WORDS = Object.freeze({
  head: "Head",
  torso: "Chest",
  pelvis: "Hips",
  arm_l: "Left arm",
  arm_r: "Right arm",
  leg_l: "Left leg",
  leg_r: "Right leg",
});
const PAIR = Object.freeze({ arm_l: "arm_r", arm_r: "arm_l", leg_l: "leg_r", leg_r: "leg_l" });
const PAIR_WORDS = Object.freeze({ arm: "Both arms", leg: "Both legs" });

/** The word of each band and state, as the panel shows it. */
export const BAND_WORDS = Object.freeze({
  fine: "fine",
  bruised: "bruised",
  near: "near its limit",
  ko: "knocked out",
  broken: "broken",
  torn: "torn off",
});
/** The bands that the figure's key shows, in order. The three hurt states share the last colour. */
export const KEY_BANDS = Object.freeze(["fine", "bruised", "near", "hurt"]);
export const KEY_WORDS = Object.freeze({ fine: "fine", bruised: "bruised", near: "near limit", hurt: "hurt" });

/** What covers each part (server/range_progress.py KIT "parts"), in plain words. */
const COVER_ROW_WORDS = Object.freeze({ helmet: "helmet", chestpad: "chest pad", kneepads: "kneepads" });

/** The band of a part: its state when it gave out, or its load's band. */
export function partBand(p) {
  const st = String(p?.state || "");
  if (st === "ko" || st === "broken" || st === "torn") return st;
  const share = Number(p?.share) || 0;
  if (share >= READOUT.nearFrom) return "near";
  if (share >= READOUT.bruisedFrom) return "bruised";
  return "fine";
}

/** True for a band that is a hurt (the part gave out). */
export function isHurtBand(band) {
  return band === "ko" || band === "broken" || band === "torn";
}

/**
 * The cover of a part as a fact: {row, tier, name, word, factor}. ``word``: "Hard Hat" (the tier's
 * name), "No helmet" (a kit row with nothing on), "Nothing on the arms" (no gear covers the part).
 */
export function coverOf(cover, part) {
  const c = cover ? cover[part] : null;
  if (!c) {
    const limb = part.startsWith("arm") ? "arms" : part.startsWith("leg") ? "legs" : part;
    return { row: "", tier: 0, name: "", word: `Nothing on the ${limb}`, factor: 1 };
  }
  const tier = Math.max(0, Math.round(Number(c.tier) || 0));
  const name = String(c.name || "");
  const rowWord = COVER_ROW_WORDS[c.row] || "gear";
  return { row: String(c.row || ""), tier, name, word: tier > 0 && name ? name : `No ${rowWord}`, factor: Number(c.factor) || 1 };
}

// ---------------------------------------------------------------------------
// The surface: what he hit, in a word and a picture
// ---------------------------------------------------------------------------

/** The words of the goals (range_logic.js GOAL_WORDS, and the pop stages' drum). */
const GOAL_WORDS = Object.freeze({
  door: "the door",
  glass: "the glass",
  bell: "the bell",
  bricks: "the bricks",
  shutter: "the shutter",
  timber: "the timber",
  drum: "the drum",
  gong: "the gong",
});
/** The words of the other pieces of the stages, by key (server/range_levels.py, range_flight.py). */
const PIECE_WORDS = Object.freeze({
  backstop: "the end wall",
  end: "the end wall",
  divider: "the divider",
  ceiling: "the ceiling",
  roof: "the roof",
  lintel: "the wall over the door",
  beam: "the steel beam",
  plate: "the steel wall",
  ledge: "the ledge",
  ledge_post: "the ledge",
  tower: "the tower",
  tower_post: "the tower",
  pier: "the pier",
  pier_post: "the pier",
  mid_pier: "the pier",
  shelf: "the shelf",
  shelf_post: "the shelf",
  sill: "the sill",
  cap: "the wall's top",
  foam: "the foam",
  catch_pad: "the foam",
  pad: "the hanging pad",
  wall: "the wall",
  front: "the front wall",
  kerb1: "the kerb",
  kerb2: "the kerb",
});
const TOY_WORDS = Object.freeze({ mattress: "the mattress", spring: "the spring", pad: "the bounce pad" });
// The pieces of his machine (server/machine.py PIECES)
const MACHINE_WORDS = Object.freeze({
  kicker: "your bounce pad",
  spring: "your spring",
  ramp: "your ramp",
  fan: "your fan",
  tramp: "your trampoline",
  balloons: "your balloons",
  rocket: "your rocket",
  cannon: "your cannon",
  rollers: "your rollers",
  stretcher: "your stretcher",
  whirler: "your whirler",
  deck: "your platform",
  pump: "your pump",
  press: "your press",
  wobbler: "your wobbler",
  tube: "your tube",
  seesaw: "your seesaw",
  zipline: "your zip line",
  conveyor: "your conveyor",
  button: "your button",
  weight: "your weight",
  // The places along his track (server/range_zones.py): their things
  zone_house: "a rooftop",
  zone_pier: "the pier",
  zone_pad: "a lily pad",
  zone_island: "the island",
  zone_mesa: "a canyon wall",
  zone_heap: "a scrap heap",
  zone_tyres: "the tyre wall",
  zone_line: "a clothesline",
  zone_crush: "the crusher",
  zone_grab: "the magnet",
  zone_bolt: "the lightning",
});
// The pieces of his machine that he lands on (the others hold him: "in your cannon")
const ON_PIECE = new Set(["deck", "kicker", "spring", "ramp", "tramp", "wobbler", "fan", "conveyor", "button", "zipline",
  "zone_house", "zone_pier", "zone_pad", "zone_island", "zone_mesa", "zone_heap", "zone_tyres", "zone_line", "zone_grab"]);
const MAT_WORDS = Object.freeze({
  concrete: "the concrete",
  brick: "the bricks",
  wood: "the wood",
  steel: "the steel",
  glass: "the glass",
  cardboard: "the cardboard",
  brass: "the brass",
  foam: "the foam",
  rubber: "the bounce pad",
});
/** The Far Field's ground bands (server/range_far.py LAP_BANDS) and the yard. */
const BAND_GROUND_WORDS = Object.freeze({
  pond: "the pond",
  meadow: "the trampoline meadow",
  ice: "the ice",
  jelly: "the jelly hills",
  turf: "the turf",
  yard: "the lawn",
  lawn: "the lawn",
});
const LAUNCHER_WORDS = Object.freeze({ sling: "the sling's push", cannon: "the cannon's push" });

/**
 * What a hit's ``by`` (server/range_readout.py describe_party) is: {kind, word, mat, toy, goal}.
 * ``kind`` picks the picture: floor, ceiling, wall, side, piece, debris, launcher, stretch, unknown.
 * ``mat`` is the picture's material (a key of range_look/palette.js MATERIALS, or a ground band).
 */
export function surfaceOf(by) {
  const kind = String(by?.kind || "unknown");
  if (kind === "floor") {
    const band = String(by?.band || "");
    if (band) return { kind, word: BAND_GROUND_WORDS[band] || "the ground", mat: band, toy: "", goal: false };
    return { kind, word: "the floor", mat: "lane", toy: "", goal: false };
  }
  if (kind === "ceiling") return { kind, word: "the ceiling", mat: "concrete", toy: "", goal: false };
  if (kind === "wall") return { kind, word: "the back wall", mat: "concrete", toy: "", goal: false };
  if (kind === "side") return { kind, word: "the side of the lane", mat: "concrete", toy: "", goal: false };
  if (kind === "debris") return { kind, word: "the broken pieces", mat: "debris", toy: "", goal: false };
  if (kind === "launcher") return { kind, word: LAUNCHER_WORDS[by?.key] || "the launch", mat: String(by?.key || "sling"), toy: "", goal: false };
  if (kind === "stretch") return { kind, word: "a stretch in the air", mat: "", toy: "", goal: false };
  // A piece of his machine (server/machine.py): "your cannon"
  if (kind === "machine") return { kind, word: MACHINE_WORDS[by?.key] || "your machine", mat: "", toy: "", goal: false };
  if (kind === "piece") {
    const key = String(by?.key || "");
    const mat = String(by?.mat || "");
    const toy = String(by?.toy || "");
    const goal = Boolean(by?.goal);
    let word = "";
    if (toy) word = TOY_WORDS[toy] || "a toy";
    else if (goal) word = GOAL_WORDS[key] || "the goal";
    else word = PIECE_WORDS[key] || (String(by?.piece) === "pad" ? "the bounce pad" : MAT_WORDS[mat] || "a wall");
    return { kind, word, mat: toy === "mattress" ? "foam" : mat || "concrete", toy, goal };
  }
  return { kind: "unknown", word: "a hit", mat: "", toy: "", goal: false };
}

/** Where a hurt happened, in a few words: "on the bricks", "at the launch", "in the air". */
function whereOf(hit) {
  const s = surfaceOf(hit?.by);
  if (s.kind === "launcher" || hit?.when === "launch") return "at the launch";
  if (s.kind === "stretch") return "in the air";
  if (s.kind === "machine") return `${ON_PIECE.has(String(hit?.by?.key)) ? "on" : "in"} ${s.word}`;
  if (s.kind === "unknown") return "";
  return `on ${s.word}`;
}

/**
 * The run card's headline after a knock-out or a lost limb: a plain statement of what happened,
 * with no advice (the owner, 2026-12-09: the card is an info panel). "Knocked out on the bricks.",
 * "Right arm torn off on the bricks.", "Both legs torn off at the launch.", "Left leg broken on
 * the floor." From the run's record (last_run.hurt: the part that the run names, and its cause);
 * with no record, from last_run.part and why. "" for a run with no hurt.
 */
export function hurtHeadline(run) {
  const res = String(run?.result || "");
  if (res !== "ko" && res !== "pop") return "";
  const part = String(run.part || "");
  const why = String(run.why || "");
  const hits = Array.isArray(run.hurt?.hits) ? run.hurt.hits : [];
  const lead = hits.find((h) => h?.part === part && h?.state) || hits.find((h) => h?.state) || null;
  const state = String(lead?.state || (res === "ko" ? "ko" : why.startsWith("tear") ? "torn" : "broken"));
  const where = lead ? whereOf(lead) : why.endsWith("_launch") ? "at the launch" : "";
  let what = "Knocked out";
  if (state !== "ko") {
    const p = String(lead?.part || part);
    let who = PART_WORDS[p] || "A limb";
    const mate = PAIR[p];
    if (lead && mate && hits.some((h) => h?.part === mate && h?.state === state && whereOf(h) === where)) who = PAIR_WORDS[p.slice(0, 3)] || who;
    what = `${who} ${BAND_WORDS[state] || state}`;
  }
  return `${what}${where ? ` ${where}` : ""}.`;
}

// ---------------------------------------------------------------------------
// The model of the panel
// ---------------------------------------------------------------------------

/** A share as the panel's percent of the limit ("122%"). */
export function pct(share) {
  return `${Math.round(100 * Math.max(0, Number(share) || 0))}%`;
}

/** The fill of the load bar (0 to 1) and the place of the limit's mark on it. */
export function barOf(share) {
  const s = Math.max(0, Number(share) || 0);
  return { fill: Math.min(1, s / READOUT.barMax), limit: 1 / READOUT.barMax, over: s > 1 };
}

/** One row of the panel from one hit of the record. */
function rowOf(hit, cover) {
  const part = String(hit.part || "");
  const band = partBand(hit);
  return {
    parts: [part],
    word: PART_WORDS[part] || part,
    band,
    bandWord: BAND_WORDS[band],
    how: String(hit.how || "crush"),
    share: Number(hit.share) || 0,
    pct: pct(hit.share),
    bar: barOf(hit.share),
    surface: surfaceOf(hit.by),
    n: Array.isArray(hit.n) ? [Number(hit.n[0]) || 0, Number(hit.n[1]) || 0] : null,
    at: Array.isArray(hit.at) ? [Number(hit.at[0]) || 0, Number(hit.at[1]) || 0] : null,
    speed: Math.round(Number(hit.speed_mps) || 0),
    when: String(hit.when || "flight"),
    pose: String(hit.pose || ""),
    cover: coverOf(cover, part),
  };
}

/** Two rows of a pair (both legs) with the same state and the same cause become one row. */
function joinPairs(rows) {
  const out = [];
  for (const r of rows) {
    const p = r.parts[0];
    const mate = PAIR[p];
    const twin = mate ? out.find((o) => o.parts.length === 1 && o.parts[0] === mate) : null;
    if (
      twin &&
      twin.band === r.band &&
      twin.surface.kind === r.surface.kind &&
      twin.surface.word === r.surface.word &&
      twin.how === r.how
    ) {
      twin.parts.push(p);
      twin.word = PAIR_WORDS[p.slice(0, 3)] || twin.word;
      if (r.share > twin.share) {
        twin.share = r.share;
        twin.pct = r.pct;
        twin.bar = r.bar;
        twin.speed = Math.max(twin.speed, r.speed);
      }
      continue;
    }
    out.push(r);
  }
  return out;
}

/**
 * The model of the read-out for one run. ``run``: SCENE.range.last_run. ``level``: the stage's row of
 * HELLO.range (levels or courses: its size and pieces, in rig coordinates). ``toys``: the toys on
 * the course (SCENE.range.toybox.pieces). Returns
 * {mode, figure, rows, strip, wide, meters}:
 * - mode: "hurt" (a knock-out or a lost limb), "miss" (no hurt, the goal not met), "close" (a whole
 *   run with a part near its limit: only the small figure), or "" (nothing to show);
 * - figure: {parts: {part: {band, share, cover}}, badges: {part: row number}} or null;
 * - rows: the rows (at most READOUT.rowsMax);
 * - strip: {size, pieces, path, stop, front, marks, goal, miss} or null (no strip on the Far Field);
 * - miss: the facts of a miss (missFacts) or null: a failed try always says what happened;
 * - meters: last_run.meters (the run's top speed, the hit that decided it, and the marks), or null.
 */
export function readoutModel(run, level = null, toys = null) {
  const h = run?.hurt;
  // The run's top speed and its hit on the meters' scale (server/range_meters.py, range_meters.js)
  const meters = run?.meters && typeof run.meters === "object" ? run.meters : null;
  if (!run || !h || typeof h !== "object") return { mode: "", figure: null, rows: [], strip: null, miss: null, wide: false, meters };
  const res = String(run.result || "");
  const parts = h.parts || {};
  const cover = h.cover || {};
  const hurt = res === "ko" || res === "pop";
  const figParts = {};
  let top = 0;
  for (const p of PARTS) {
    const row = parts[p] || {};
    const band = partBand(row);
    figParts[p] = { band, share: Number(row.share) || 0, cover: coverOf(cover, p) };
    if (!isHurtBand(band)) top = Math.max(top, figParts[p].share);
  }
  let mode = "";
  if (hurt) mode = "hurt";
  else if (res === "weak") mode = "miss";
  else if (top >= READOUT.clearFigureFrom) mode = "close";
  if (!mode) return { mode, figure: null, rows: [], strip: null, miss: null, wide: false, meters };
  let rows = (Array.isArray(h.hits) ? h.hits : []).map((x) => rowOf(x, cover));
  rows = rows.filter((r) => isHurtBand(r.band) || r.share >= READOUT.rowsFrom);
  if (mode === "close") rows = [];
  rows = joinPairs(rows).slice(0, READOUT.rowsMax);
  const badges = {};
  rows.forEach((r, i) => {
    for (const p of r.parts) badges[p] = i + 1;
  });
  const figure = mode === "miss" && !rows.length ? null : { parts: figParts, badges };
  const strip = stripOf(run, level, rows, toys);
  const miss = mode === "miss" ? missFacts(run, level) : null;
  return { mode, figure, rows, strip, miss: miss && miss.line ? miss : null, wide: mode === "hurt" || rows.length > 0, meters };
}

// ---------------------------------------------------------------------------
// The strip: the course from the side
// ---------------------------------------------------------------------------

/** The goal that the card's line names (last_run.piece), or the first goal that is not met. */
function goalOf(run) {
  const goals = Array.isArray(run?.goals) ? run.goals : [];
  return goals.find((g) => g.key === run?.piece) || goals.find((g) => !g.met) || null;
}

/** A piece of the stage (rig coordinates) as a segment: [x0, y0, x1, y1, r]. */
export function pieceSeg(pc) {
  const x = Number(pc?.pos?.[0]) || 0;
  const y = Number(pc?.pos?.[1]) || 0;
  const a = Number(pc?.angle) || 0;
  const hl = 0.5 * (Number(pc?.length) || 0);
  return [x - hl * Math.cos(a), y - hl * Math.sin(a), x + hl * Math.cos(a), y + hl * Math.sin(a), Number(pc?.r) || 0.1];
}

/**
 * The facts of a miss, from the run and the stage: {kind, goal, gapM, share}. ``kind``:
 * "short" (he stopped before the goal: ``gapM`` from his body's farthest point to its near face),
 * "over", "under", "high" (he hit the wall over it), "soft" (he hit it too softly: ``share`` of its
 * need), or "" (no goal).
 */
export function missOf(run, level) {
  if (String(run?.result || "") !== "weak") return { kind: "", goal: "", gapM: 0, share: 0 };
  const why = String(run.why || "");
  const g = goalOf(run);
  const key = String(run.piece || g?.key || "");
  const share = g ? Math.min(0.99, (Number(g.force_n) || 0) / Math.max(1, Number(g.need_n) || 0)) : 0;
  let kind = why;
  if (why === "over") kind = run.passed === "under" ? "under" : "over";
  else if (why === "short" && run.passed === "high") kind = "high";
  let gapM = 0;
  if (kind === "short") {
    const pc = (level?.pieces || []).find((p) => p.key === key);
    const front = Number(run?.hurt?.front_x);
    if (pc && Number.isFinite(front)) {
      const [x0, , x1, , r] = pieceSeg(pc);
      gapM = Math.max(0, Math.min(x0, x1) - r - front);
    }
  }
  return { kind, goal: key, gapM, share };
}

/** A force as the row's text: "850 N", "3.2 kN" (range_meters.js fmtForce). */
function fmtN(n) {
  const f = Math.max(0, Number(n) || 0);
  return f >= 1000 ? `${(f / 1000).toFixed(1)} kN` : `${Math.round(f)} N`;
}

/** A distance as the row's text: "12.2 m". */
const fmtM = (m) => `${(Math.max(0, Number(m) || 0)).toFixed(1)} m`;

/**
 * The facts of a miss in one row (the owner's rule: a failed try always says what happened, as a
 * fact, with no advice). From the run and the stage: {kind, goal, goalWord, line, bar} or null.
 * ``line``: one plain sentence ("Stopped 12.2 m short of the glass, after a hit on the wall.",
 * "Hit the gong with 2.8 kN. It needs 5.2 kN.", "Flew over the drum and stopped 4.1 m past it.").
 * ``bar``: one scale (or null): {unit: "force" | "distance", fill, mark, value, need}: the fill is
 * his hit or how far he came, the mark is the goal's need or where the goal stands, both on the
 * same scale (0 to 1), and the two texts.
 */
export function missFacts(run, level) {
  if (String(run?.result || "") !== "weak") return null;
  const miss = missOf(run, level);
  const g = goalOf(run);
  const key = miss.goal;
  if (!key) return null;
  const goalWord = GOAL_WORDS[key] || "the goal";
  const pc = (level?.pieces || []).find((p) => p.key === key);
  const launchX = Array.isArray(level?.launch) ? Number(level.launch[0]) || 0 : 0;
  let near = null;
  let far = null;
  if (pc) {
    const [x0, , x1, , r] = pieceSeg(pc);
    near = Math.min(x0, x1) - r;
    far = Math.max(x0, x1) + r;
  }
  const front = Number(run?.hurt?.front_x);
  const stopX = Array.isArray(run?.hurt?.stop) ? Number(run.hurt.stop[0]) : NaN;
  // What stopped him: the hit that decided the run, when it was on a piece that is not the goal
  const hit = run?.meters?.hit || null;
  const hs = hit && hit.kind === "piece" && hit.key !== key ? surfaceOf({ kind: "piece", key: hit.key }) : null;
  const by = hs ? hs.word : "";
  let line = "";
  let bar = null;
  if (miss.kind === "soft") {
    const force = Number(g?.force_n) || 0;
    const need = Number(g?.need_n) || 0;
    line = force > 0 ? `Hit ${goalWord} with ${fmtN(force)}. It needs ${fmtN(need)}.` : `Touched ${goalWord}. It needs ${fmtN(need)}.`;
    const top = Math.max(need, force, 1);
    bar = { unit: "force", fill: force / top, mark: need / top, value: fmtN(force), need: `needs ${fmtN(need)}` };
  } else if (miss.kind === "short") {
    if (miss.gapM >= 0.05) line = `Stopped ${fmtM(miss.gapM)} short of ${goalWord}${by ? `, after a hit on ${by}` : ""}.`;
    else line = `Stopped at ${goalWord} and did not hit it.`;
    if (near != null && Number.isFinite(front) && near > launchX) {
      const span = near - launchX;
      bar = { unit: "distance", fill: Math.max(0, Math.min(1, (front - launchX) / span)), mark: 1, value: fmtM(front - launchX), need: `${goalWord} at ${fmtM(span)}` };
    }
  } else if (miss.kind === "over" || miss.kind === "under") {
    const past = far != null && Number.isFinite(stopX) ? stopX - far : 0;
    const how = miss.kind === "over" ? "Flew over" : "Went under";
    line = past >= 0.5 ? `${how} ${goalWord} and stopped ${fmtM(past)} past it.` : `${how} ${goalWord}.`;
    if (near != null && Number.isFinite(stopX) && stopX > near && near > launchX) {
      const span = Math.max(stopX, far ?? stopX) - launchX;
      bar = { unit: "distance", fill: 1, mark: (near - launchX) / span, value: fmtM(stopX - launchX), need: `${goalWord} at ${fmtM(near - launchX)}` };
    }
  } else if (miss.kind === "high") {
    // The lintel's own name says where it is ("the wall over the door"): no second "above the door"
    line = hit?.key === "lintel" && by ? `Hit ${by}.` : `Hit ${by && by !== "a wall" ? by : "the wall"} above ${goalWord}.`;
  }
  return line ? { kind: miss.kind, goal: key, goalWord, line, bar } : null;
}

function stripOf(run, level, rows, toys) {
  const h = run?.hurt || {};
  const size = Array.isArray(level?.size) ? level.size : null;
  // No strip on an endless course (the Far Field): its rows name the ground
  if (!size || level?.endless || level?.mode === "field") return null;
  const pieces = (Array.isArray(level?.pieces) ? level.pieces : []).map((pc) => ({
    seg: pieceSeg(pc),
    key: String(pc.key || ""),
    kind: String(pc.kind || ""),
    mat: String(pc.params?.mat || ""),
    goal: Boolean(pc.goal),
  }));
  const goals = Array.isArray(run.goals) ? run.goals : [];
  for (const p of pieces) {
    const g = goals.find((x) => x.key === p.key);
    p.met = Boolean(g?.met);
  }
  const path = (Array.isArray(h.path) ? h.path : []).map((q) => [Number(q[0]) || 0, Number(q[1]) || 0]);
  const stop = Array.isArray(h.stop) ? [Number(h.stop[0]) || 0, Number(h.stop[1]) || 0] : path[path.length - 1] || null;
  const launch = Array.isArray(level?.launch) ? [Number(level.launch[0]) || 0, Number(level.launch[1]) || 0] : [0, 0];
  const marks = rows.map((r, i) => {
    const at = r.surface.kind === "launcher" || !r.at ? [launch[0], launch[1] + 0.4] : r.at;
    return { n: i + 1, at, band: r.band };
  });
  const miss = missOf(run, level);
  return {
    size: [Number(size[0]) || 10, Number(size[1]) || 5],
    launch,
    pieces,
    path,
    stop,
    front: Number.isFinite(Number(h.front_x)) ? Number(h.front_x) : null,
    marks,
    miss,
    // The player's toys on the course (SCENE.range.toybox.pieces: {toy, x})
    toys: (Array.isArray(toys) ? toys : []).map((t) => ({ toy: String(t.toy || ""), x: Number(t.x) || 0 })),
  };
}

/** The text of a miss's label in the strip (a few words, no sentence). */
export function missLabel(miss) {
  if (!miss || !miss.kind) return "";
  if (miss.kind === "short") return miss.gapM >= 0.05 ? `${miss.gapM.toFixed(1)} m short` : "stopped at it";
  if (miss.kind === "over") return "over it";
  if (miss.kind === "under") return "under it";
  if (miss.kind === "high") return "hit above it";
  if (miss.kind === "soft") return `${pct(miss.share)} of the force`;
  return "";
}
