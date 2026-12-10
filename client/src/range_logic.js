/**
 * The Range's page logic with no three.js and no DOM (docs/RANGE.md section 8), so node tests
 * can run it (tests/e2e/test_range_logic.mjs).
 *
 * - Frames: the still overview of a whole rig, and the still launcher view (10 m wide at 16:9,
 *   so that Boop stands about 75 px tall at 1920x1080). The launcher stands at LAUNCHER_FRAC of the
 *   width and Boop's seat at seatUp(aspect) of the height: a full pull back, back and down, or
 *   straight down ends inside the page with a margin. A solid band at the top of the screen holds
 *   the page's controls: the frames keep the rig and Boop under it (``topFrac``).
 * - The start zoom: a stage opens wide enough that its first goal shows (startZoom).
 * - The player's zoom: the wheel makes the play view wider or closer (PlanView), before the press
 *   and during the aim. The flight camera keeps that width (homeFrame). Only the player zooms; a
 *   stage opens at its start zoom.
 * - The flight camera: it follows Boop in x and y with a critically damped spring. It never
 *   shakes, rolls, zooms or pans on its own: the view keeps its size, only its centre moves.
 * - The camera sits LENS.liftFrac of the view's height over the view's centre, and a lens shift
 *   keeps the view where it is: it looks down on the lane a little, as before the floor went up.
 * - The stage intro: a still frame of the whole rig for 1.0 s, then a 0.25 s cross-fade to the
 *   still launcher view. A click or a key skips it.
 * - The aim: a drag from Boop or the launcher sets the pull (0 to 1) and the angle. Boop flies
 *   along the line of the drag, always forward: a drag back shoots against it (a sling), a drag
 *   forward along it, a drag straight up or down shoots up. A full pull is a drag of the same
 *   page pixels at every zoom (dragFullPx), and an arrow shows the true first metres of the path.
 * - The planning view (PlanView): before a launch the player pans and zooms over the stage.
 * - The run card: one line, the pay, up to two buys, and Again or Next.
 * - The warmth of a part (50 to 100 percent of its limit) and the sparks of gear (75 percent on).
 */

import { formatMoney } from "./range_money.js";
import { hurtHeadline } from "./hurt_readout.js";

export const INTRO = Object.freeze({ stillS: 1.0, fadeS: 0.25 });
export const FOLLOW = Object.freeze({
  aimFracX: 0.3, // Boop sits at this part of the view width from the left as he flies right
  leadPerMps: 0.04, // m of look-ahead per m/s of his smoothed forward speed
  leadMaxM: 0.45, // at most this much (he sits at about 0.23 of the width at 30 m/s: room to brake behind him)
  velTauS: 0.18, // s: the smoothing of his speed for the lead and the follow's feed-forward
  leadDropTauS: 0.18, // s: the lead falls this fast when he slows
  ffTauS: 0.03, // s: the smoothing of the target's speed (the follow's feed-forward)
  braceS: 0.5, // s: a wall in his path this soon: the view eases so he meets it at braceFrac of the width
  braceFrac: 0.55, // (room behind him for the rebound: no view can turn round in time at 30 m/s)
  braceR: 0.2, // m: his size round his centre for the wall test
  airM: 0.32, // m: his centre over the floor by more than this: he is in the air (he falls with g)
  floorStopS: 0.08,
  holdStopS: 0.05, // s: while the target holds or goes forward, a stop of the scroll eases out in this time (no turn back)
  holdBackM: 0.3, // m: and a view that stops up to this far past its target stays; further, it settles back once
  floorBrakeFrac: 0.25, // the floor stop takes over when it needs this share of accelMax
  slackM: 1.5, // a rebound to the left under this holds the view still (the scroll goes forward)
  omegaX: 5.5, // rad/s: the critically damped follow in x
  omegaY: 3.2, // rad/s: the gentler pedestal in y
  dampX: 1.2, // the x follow's damping ratio: a little over critical pays for the acceleration's lag (no wobble after a stop)
  accelSoft: 150, // m/s^2: the follow's own bound on each axis (the launch of a fast shot eases in)
  accelMax: 600, // m/s^2: the hard bound, used only to keep Boop in the frame (a dead stop at 34 m/s)
  accelTauS: 0.015, // s: the acceleration follows its command with this lag: no step (bounded jerk); a longer lag
  // overshoots his speed after a hard catch-up (a steep launch) and lets him sink to the bottom edge
  keepM: 0.5, // Boop's centre stays this far inside the left and right edges
  keepFrontS: 0.08, // and in front of him this much more per m/s (at most keepFrontFrac of the width)
  keepFrontFrac: 0.42,
  keepTopM: 0.45, // under the top band
  keepBottomM: 0.3, // over the bottom edge
  keepAheadS: 0.6, // s: the keep acts on a line that he would cross this soon
  keepGoFrac: 0.25, // the follow's overshoot past its target that the keep allows for (keepAxis toGo)
  riseFrac: 0.65, // floor-anchored while his predicted top stays under this part of the play space over the floor
  predictS: 0.45, // s: the pedestal looks this far ahead on his ballistic path, so it rises before he leaves
  bandLow: 0.3, // but it keeps Boop between these parts of the playable height while it looks ahead
  bandHigh: 0.75,
  riseUnderBandFrac: 0.03, // the look-ahead's top stays this share of the play space under bandHigh
  floorMarginM: 0.35, // the overview: the floor sits this far above the bottom of the view
  // A view with no floor frame of its own (``floorCy``): the floor sits this share of its height
  // over its bottom (the play view's at 16:9 and zoom 1; stageFrames gives each page its own)
  floorFrac: 0.35,
  // The height's dead band (no shake by design): the y target moves only where the free target
  // pushes past deadM round it, so a turn back needs a move of 2 deadM, and none comes within
  // turnHoldS of the last turn (the proof's shake: two turns in 0.4 s). Boop's keep in the frame
  // (ScrollCamera) does not wait for it.
  deadM: 0.15,
  turnHoldS: 0.5,
  // m/s: while he falls through the air faster than this, the held target does not go up (a stall
  // holds his drawn place while the look-ahead goes on: the free target jumped up, the hold kept the
  // view's target there for turnHoldS, and the keep dragged the view down against it: a turn)
  fallNoRiseMps: 1.0,
  g: 9.81,
});
/**
 * The camera's own estimate of Boop's motion (BoopTrack). His drawn place is no good for a speed:
 * the page draws the snapshots as they come, so it holds for a frame or two when a tick is late (a
 * barrier break) and then jumps, and a speed from frame to frame falls to zero and spikes. The
 * snapshots' own sim times give his true speed; the server's pace (sim time per wall second)
 * scales it to the screen's time (a server behind real time shows him slower).
 */
export const TRACK = Object.freeze({
  velTauS: 0.03, // sim s: the smoothing of his speed from snapshot to snapshot
  maxGapS: 0.1, // sim s: two snapshots further apart than this give no speed
  // wall s: the server's pace is its sim time over the wall time of the snapshots in this window. A
  // late tick and the catch-up after it cancel out (a smoothing of each step's rate kept a 100 ms
  // stall as a pace of 0.82 for a second: the view 8 percent slow, his fall 17 percent)
  paceWinS: 1.0,
  paceMinS: 0.1, // wall s: a shorter span gives no pace yet
  maxDtS: 0.25, // s: the longest step of the estimate and the camera (a stalled page)
  maxSpeed: 150, // m/s: a faster move from one snapshot to the next is a jump (a reset), no speed
  // The page draws him between the last two snapshots and holds him at the last one: with no
  // snapshot for coastS plus coastTicks snapshot gaps (wall), his drawn place stands still, and the
  // estimate's forward speed fades to zero with fadeS (the scroll comes to rest with him). His
  // height's speed goes on with g for coastYS (a short stall in a fall: he falls on); a fade there
  // would read as a rise and turn the height's target
  coastS: 0.02,
  coastTicks: 1.5,
  coastYS: 0.15,
  fadeS: 0.05,
  // s: for this long after the launch (kick) a stall does not fade his speed (he flies on from the
  // launcher), and the snapshots move the estimate from the launch's speed more slowly (kickTauS:
  // the push's first ticks are slow while the plate gathers speed). A page that holds each hard tick
  // of the push (a contact stall) saw him stand in the seat for 0.2 s and then jump 3 m up, out of a
  // view with the floor 43 percent up
  kickS: 0.3,
  kickTauS: 0.12,
});
export const AIM = Object.freeze({
  // A drag within this angle of the vertical shoots up (a pull straight down or a point straight up)
  upWithinDeg: 15,
  // A full pull is a drag of this share of the page's 16:9 height: the page's height, or 9/16 of its
  // width on a narrower page (dragFullPx). It is page pixels, the same at every zoom: a wider view
  // does not make the pull tighter. 0.37: 400 px at 1920x1080 and 312 px at 1500x1190, so that a
  // light (0.3), a middle (0.6) and a full pull lie 120 px apart at 1080. Before: 0.16 of the width
  // (307 px), and the owner found it "tight" ("not enough space to pull it back for power",
  // 2026-12-07). The launcher's stroke on the screen counts when it is longer (it never is at 1:1).
  fullDragFrac: 0.37,
  // A full pull straight down from Boop ends at least this share of the page's height over its
  // bottom (seatUp): 54 px at 1080 (36 px at 720), with the cannon's Boop 0.03 m under the seat 48 px
  // or more. The ground sits as low as that allows: the page's lower part shows the stage, not the
  // near ground (2026-12-08: 0.09 left 40 percent of the page under the lane)
  downRoomFrac: 0.05,
  // The aim's arc of dots: the first metres of the path (or to the floor), a dot each dotM, from
  // startM out of the seat (closer, a dot would lie on Boop)
  arcM: 2.5,
  dotM: 0.2,
  startM: 0.35,
  // His centre stops over the floor by this much (the arc ends where he meets it)
  floorM: 0.2,
  g: 9.81,
});
/**
 * The live aim's arrow (the owner, 2026-12-07: "make the arrow show the angle, vector, direction"):
 * one solid arrow from Boop along the true first metres of his path. Its length shows the power:
 * minM at the least pull that counts, maxM at a full pull. Its shaft starts startM out of the seat
 * (off Boop's body). Sizes in m; ``stepM``: the spacing of the shaft's points along the path.
 */
export const AIM_ARROW = Object.freeze({
  minM: 0.5,
  maxM: 2.4,
  startM: 0.3,
  stepM: 0.05,
  maxPts: 64,
  shaftW: 0.08,
  headLen: 0.26,
  headW: 0.26,
  rimM: 0.022, // the dark rim round the white arrow (it reads on the sky and on the ground)
});
/**
 * The mark on Boop in a wider view (the owner zooms far out to plan, and Boop and the launcher get
 * small): a white ring with a dark rim round his centre, the same size on the page at every zoom
 * (sizes in m in the play view: a ring 58 px round at 1920x1080). It fades in from ``fromZoom`` to
 * ``fullZoom`` (the view's width over the play view's), before the launch only.
 */
export const BOOP_MARK = Object.freeze({ fromZoom: 1.3, fullZoom: 1.7, rM: 0.3, lineM: 0.035, rimM: 0.022 });

/** The mark's strength (0 to 1) at ``zoom`` (the view's width over the play view's). */
export function boopMarkAlpha(zoom) {
  return clamp(((Number(zoom) || 1) - BOOP_MARK.fromZoom) / (BOOP_MARK.fullZoom - BOOP_MARK.fromZoom), 0, 1);
}
// The launcher sits at this part of the view width from the left (3 m of the 10 m view). Boop's seat
// (LAUNCHER_SEAT_M over the launch point) sits seatUp(aspect) of the page's height over its bottom:
// the room of a full pull straight down and AIM.downRoomFrac under it, so the ground sits as low as a
// full pull down allows (2026-12-07: the lower half of the page was empty). Boop sits 0.67 m (the
// sling) or 0.37 m (the cannon) over the launch point: at 1920x1080 a full pull (400 px) straight
// back ends 176 px inside the left edge and straight down 91 px or more over the bottom; at 1500x1190
// (312 px) 138 px and 103 px. Before, the launch point sat at 43 percent of the height on each page
// (a full pull down ended 135 px up at 1080 and 256 px up at 1500x1190).
export const LAUNCHER_FRAC = 0.3;
/** Boop's seat's height over the page's bottom, as a share of the page's height (width / height ``aspect``). */
export function seatUp(aspect) {
  const a = aspect > 0.2 ? aspect : 16 / 9;
  return AIM.fullDragFrac * Math.min(1, (9 / 16) * a) + AIM.downRoomFrac;
}
// The player's zoom scales the play view round this point: Boop's seat at rest, this far over the
// launch point (the sling's seat is 0.67 m up, the cannon's 0.37 m). So Boop, not only the launcher,
// keeps his place on the page and a full pull its room at every zoom (round the launch point a view
// zoomed far out drew him 70 px lower at 1080: a full pull down ended 64 px over the bottom)
export const LAUNCHER_SEAT_M = 0.4;
/**
 * The camera sits this share of the view's height over the view's centre and looks level; a lens
 * shift keeps the view's frame where it is (range_mode's camera). With the floor at 43 percent of
 * the height, a camera at the view's centre would see the lane edge on; this one sees it from about
 * 1.5 m up in the play view, as a person would, and the horizon stands at 70 percent of the height.
 */
export const LENS = Object.freeze({ liftFrac: 0.2 });
// Behind the launcher's x = 0: the sling's pouch draws Boop back 0.65 m at most (he is 0.2 m round),
// the cannon's breech ends 0.55 m back with its rim 0.24 m round and a recoil of 0.08 m: the launcher
// view keeps this much on its left at least.
export const LAUNCHER_BACK_M = 1.0;
/**
 * The zoom that a stage opens at (2026-12-07: a new player sees Boop, the launcher and the first
 * goal with no wheel): the play view scaled round Boop's seat until the first goal (the goal with
 * the least x, as the goal sign; of a long goal its first seenM) shows with marginFrac of the view
 * to its right and over it, under the page's band. Never closer than the play view.
 * At most capZoom (2026-12-08, the orchestrator: Boop at 20 px on stage 5 is worse than a goal one
 * pan or one wheel notch away): Boop is at least 38 px at 1920x1080. Stages 3 and 5 open at the cap
 * (2.45 and 3.77 before); the goal sign, a pulse of the edge tab on its side and the course map in
 * the top bar show the way to the goal (frames' ``goalHidden``).
 */
export const START = Object.freeze({ seenM: 4.0, marginFrac: 0.06, capZoom: 2.0 });
export const WARM = Object.freeze({ from: 0.5, sparkFrom: 0.75 });
/**
 * A barrier break: 18 to 24 chunks fly on with Boop (client only: they fall and settle, no
 * physics). ``carry``: the part of Boop's speed that a chunk takes; ``nearHit``: the part of the
 * chunks that start near the point where Boop went through.
 */
export const DEBRIS = Object.freeze({ min: 18, max: 24, pool: 96, carry: [0.55, 0.95], nearHit: 0.6, minSpeed: 3.0 });
const DEBRIS_SHAPE = Object.freeze({
  glass: { size: [0.06, 0.17], dims: [1.5, 0.08, 1.0] }, // shards: wide and thin
  cardboard: { size: [0.09, 0.22], dims: [1.3, 0.12, 1.1] }, // flaps
  wood: { size: [0.07, 0.2], dims: [2.6, 0.35, 0.45] }, // splinters: long and thin
  brick: { size: [0.1, 0.17], dims: [1.5, 0.75, 0.8] }, // blocks
});

export function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

/**
 * The rig's box in world coordinates: x from the launcher's left to the rig's width, y from the
 * floor to its height. ``level``: a HELLO.range.levels row; ``rigX``/``rigY``: the world x and y
 * of the rig's x = 0, y = 0.
 */
export function rigBox(level, rigX, rigY) {
  const size = Array.isArray(level?.size) ? level.size : [20, 6];
  let x0 = Math.min(-1.5, Number(level?.launch?.[0] ?? 0) - 1.5);
  let x1 = Number(size[0]) || 20;
  let y1 = Number(size[1]) || 6;
  for (const p of level?.pieces || []) {
    const half = 0.5 * (Number(p.length) || 0);
    const a = Number(p.angle) || 0;
    const dx = Math.abs(Math.cos(a)) * half;
    const dy = Math.abs(Math.sin(a)) * half;
    x0 = Math.min(x0, Number(p.pos[0]) - dx - 0.3);
    x1 = Math.max(x1, Number(p.pos[0]) + dx + 0.3);
    y1 = Math.max(y1, Number(p.pos[1]) + dy + 0.3);
  }
  const out = { x0: rigX + x0, x1: rigX + x1, y0: rigY, y1: rigY + y1 };
  if (level?.endless) out.endless = true;
  return out;
}

/** A view: centre and size in metres at Boop's plane, and the height under the top band (topM). */
function view(cx, cy, w, aspect, topFrac) {
  const h = w / aspect;
  return { cx, cy, w, h, topM: topFrac * h };
}

/**
 * The still frames of a stage. ``aspect``: width / height of the canvas; ``topFrac``: the part of
 * the canvas height under the page's top band (the frames keep the rig and Boop under it).
 * - overview: the whole rig with a small margin, under the band.
 * - launcher: viewM[0] wide, the launcher at LAUNCHER_FRAC of the width (at least LAUNCHER_BACK_M
 *   from the left edge: the cannon's breech shows), Boop's seat seatUp(aspect) of the height over
 *   the bottom; a high ledge lifts the view so the launcher shows under the band.
 * - anchor: Boop's seat at rest (world x, y: LAUNCHER_SEAT_M over the launch point). The play view
 *   at another width (the player's zoom) is this view scaled round it (homeFrame): Boop keeps his
 *   place on the page.
 * Each play view has ``floorCy``: the centre of its floor frame (the same view lowered to the floor
 * by the ledge's height), the lowest that the flight's view goes.
 * - goal: the first goal's box (firstGoalBox); fit: the zoom that shows it (startZoom); start: the
 *   zoom that the stage opens at (fit, at most START.capZoom); goalHidden: the start hides the goal.
 */
export function stageFrames(level, rigX, rigY, viewM, aspect, topFrac = 0) {
  const a = aspect > 0.2 ? aspect : 16 / 9;
  const tf = clamp(Number(topFrac) || 0, 0, 0.4);
  const box = rigBox(level, rigX, rigY);
  const oSpan = level?.endless ? Math.min(box.x1 - box.x0, 180) : box.x1 - box.x0;
  const bw = oSpan + 1.0;
  const bh = box.y1 - box.y0 + 0.9;
  const ow = Math.max(bw, (bh * a) / (1 - tf));
  const overview = view(box.x0 + 0.5 * oSpan, box.y0 - 0.35 + 0.5 * (ow / a), ow, a, tf);
  const vw = Number(viewM?.[0]) || 10;
  const vh = vw / a;
  const topM = tf * vh;
  const lx = rigX + Number(level?.launch?.[0] ?? 0);
  const ly = rigY + Number(level?.launch?.[1] ?? 0);
  let cy = ly + LAUNCHER_SEAT_M + (0.5 - seatUp(a)) * vh;
  if (ly + 1.2 > cy + 0.5 * vh - topM) cy = ly + 1.2 + topM - 0.5 * vh;
  const back = Math.max(LAUNCHER_FRAC * vw, LAUNCHER_BACK_M);
  const launcher = view(lx - back + 0.5 * vw, cy, vw, a, tf);
  launcher.floorCy = cy - (ly - box.y0);
  const f = { overview, launcher, box, anchor: [lx, ly + LAUNCHER_SEAT_M], ledge: ly - box.y0 };
  f.goal = firstGoalBox(level, rigX, rigY);
  f.fit = startZoom(f, f.goal);
  f.start = Math.min(f.fit, Math.max(1, START.capZoom));
  f.goalHidden = f.fit > f.start + 1e-9;
  return f;
}

/**
 * The long courses (a level row with ``course_map``: the Brick Viaduct and the Open Field). Boop is the
 * star there (2026-12-08: the start view showed 98 m and 67 m with Boop a few pixels, the flight was
 * as wide, and a hurt Boop at rest was 12 px). The player's zoom rule stands: nothing zooms by itself.
 * - The start zoom is at most stage 1's (longFrames): Boop is as large as there. The far goal shows
 *   on the course map in the top bar, by the edge tabs, the pan and the wheel.
 * - In the flight the floor stands floorFrac of the height over the bottom (longFlightHome): no pull
 *   needs the room under him then, so the lower half of the page shows the course, not grass.
 * - The lead grows with his speed (ScrollTarget.leadCfg): perMps m for each m/s, at most maxFrac of
 *   the width, eased in riseTauS and out in dropTauS (no jerk at the release).
 * - After the run the view settles on him in settleS (RestSettle): his x in the middle of the width,
 *   his centre restFrac of the height over the bottom, at the player's zoom.
 */
export const LONG = Object.freeze({
  floorFrac: 0.17,
  perMps: 0.07,
  maxFrac: 0.16,
  riseTauS: 0.5,
  dropTauS: 0.6,
  settleS: 1.2,
  restFrac: 0.38,
  restTauS: 0.3, // s: the settle follows his place this smoothed (a roll, a twitch: no bob of the view)
  accTauS: 0.25, // s: the height's look-ahead takes his vertical acceleration this smoothed (a fan, the wings)
  liftG: 0.5, // and an upward one (a fan lifts him faster) up to this share of g
  settleMps: 2.5, // m/s: the settle starts when he is slower than this
});

/** A long course's level row (the course map in the top bar). */
export function isLongRow(level) {
  return Boolean(level?.course_map);
}

/**
 * A long course's frames: ``f`` (stageFrames) with ``long`` set and its start zoom at most ``ref``'s
 * (stage 1's frames at the same page), so Boop is at least as large as on stage 1.
 */
export function longFrames(f, ref) {
  if (!f) return f;
  f.long = true;
  const cap = Number(ref?.start);
  if (Number.isFinite(cap) && cap >= 1 && cap < f.start) f.start = cap;
  f.goalHidden = f.fit > f.start + 1e-9;
  return f;
}

/** The flight's play view on a long course: ``home`` with its floor LONG.floorFrac of the height over the bottom. */
export function longFlightHome(home, box) {
  const lo = Number(box?.y0) + (0.5 - LONG.floorFrac) * home.h;
  return { ...home, floorCy: Number.isFinite(lo) ? Math.max(home.floorCy, lo) : home.floorCy };
}

/**
 * The zoom (the width over the play view's) at which a stage's whole height (the rig box: floor to
 * its top) fills the flight's view: the floor LONG.floorFrac of the height over the bottom, the top
 * under the page's band. At least 1 (the play view).
 */
export function courseZoom(f) {
  const L = f?.launcher;
  if (!L || !(L.h > 0) || !f.box) return 1;
  const room = 1 - LONG.floorFrac - (Number(L.topM) || 0) / L.h;
  const tall = Number(f.box.y1) - Number(f.box.y0);
  if (!(room > 0) || !(tall > 0)) return 1;
  return Math.max(1, tall / (room * L.h));
}

/**
 * A short stage's frames (a row with no course map). 2026-12-09, the orchestrator: Boop was about
 * 20 px tall in the flight of the short stages, and the lower half of the page was grass. The
 * course fills the page, and Boop is as large as the course allows. Nothing zooms by itself:
 * - In the flight the floor stands LONG.floorFrac of the height over the bottom, as on a long course
 *   (longFlightHome): no pull needs the room under him then. The view goes there on the follow's
 *   spring (no jump, no zoom).
 * - A stage whose first goal lies past the start's cap (goalHidden: its start shows no goal) opens
 *   at courseZoom: the course's whole height fills the flight's view. At least the play view, never
 *   wider than its start. A course longer than that view scrolls with him (the side scroll).
 * - A stage whose start shows its goal keeps that start: the aim shows the goal (2026-12-08).
 */
export function shortFrames(f) {
  if (!f || f.long) return f;
  f.short = true;
  if (f.goalHidden) f.start = Math.max(1, Math.min(f.start, courseZoom(f)));
  f.goalHidden = f.fit > f.start + 1e-9;
  return f;
}

/** The first goal's (or course's start_target) box (world m: x0, x1, y0, y1), or null. */
export function firstGoalBox(level, rigX, rigY) {
  if (Array.isArray(level?.start_target) && level.start_target.length >= 4) {
    const [x0, x1, y0, y1] = level.start_target.map(Number);
    if ([x0, x1, y0, y1].every(Number.isFinite)) {
      return { x0: rigX + x0, x1: rigX + x1, y0: rigY + y0, y1: rigY + y1 };
    }
  }
  let best = null;
  for (const p of level?.pieces || []) {
    const x = Number(p?.pos?.[0]);
    if (!(Number(p?.params?.need_n) > 0) || !Number.isFinite(x)) continue;
    if (!best || x < Number(best.pos[0])) best = p;
  }
  if (!best) return null;
  const half = 0.5 * (Number(best.length) || 0);
  const ang = Number(best.angle) || 0;
  const dx = Math.abs(Math.cos(ang)) * half + 0.15; // and its own thickness
  const dy = Math.abs(Math.sin(ang)) * half;
  const x = rigX + Number(best.pos[0]);
  const y = rigY + Number(best.pos[1]);
  return { x0: x - dx, x1: x + dx, y0: y - dy, y1: y + dy };
}

/**
 * The zoom (the width over the play view's) that a stage opens at: the goal box ``g`` (its first
 * START.seenM) in the play view scaled round Boop's seat, with START.marginFrac of the view to its
 * right and over it under the band. 1 with no goal; at most the widest view (planWMax).
 */
export function startZoom(f, g) {
  if (!g) return 1;
  const L = f.launcher;
  const [ax, ay] = f.anchor;
  const m = START.marginFrac;
  const X = Math.min(g.x1, g.x0 + START.seenM);
  const Y = Math.min(g.y1, g.y0 + START.seenM);
  // Per unit of zoom: the view's right edge and its top under the band, from Boop's seat, less the margin
  const right = L.cx + 0.5 * L.w - ax - m * L.w;
  const up = L.cy + 0.5 * L.h - L.topM - ay - m * L.h;
  let k = 1;
  if (right > 0) k = Math.max(k, (X - ax) / right);
  if (up > 0) k = Math.max(k, (Y - ay) / up);
  return clamp(k, 1, Math.max(1, planWMax(f) / L.w));
}

/**
 * The play view ``w`` m wide (the player's zoom): stageFrames' launcher view scaled round Boop's seat
 * (``anchor``), so Boop keeps his place on the page and a full pull keeps its room. ``floorCy``: its
 * floor frame (lowered by the ledge's height), the lowest that the flight's view goes.
 */
export function homeFrame(f, w) {
  const L = f.launcher;
  const k = (Number(w) || L.w) / L.w;
  const [ax, ay] = f.anchor || [L.cx, L.cy];
  const cy = ay + (L.cy - ay) * k;
  return { cx: ax + (L.cx - ax) * k, cy, w: L.w * k, h: L.h * k, topM: L.topM * k, floorCy: cy - (Number(f.ledge) || 0) };
}

/**
 * The centre height of the floor frame ``h`` m tall with the floor FOLLOW.floorFrac of it over the
 * bottom: the play view's at its own width (a view with no ``floorCy`` of its own takes this).
 */
export function floorFrameCy(box, h) {
  return box.y0 + (0.5 - FOLLOW.floorFrac) * h;
}

/** One step of a critically damped spring (exact for a constant target). Returns [x, v]. */
export function stepDamped(x, v, target, omega, dt) {
  if (!(dt > 0)) return [x, v];
  const d = x - target;
  const e = Math.exp(-omega * dt);
  const k = v + omega * d;
  const nx = target + (d + k * dt) * e;
  const nv = (v - omega * k * dt) * e;
  return [nx, nv];
}

/**
 * Where the side-scrolling flight camera wants its centre (docs/RANGE.md section 8):
 * - x: Boop at FOLLOW.aimFracX of the width from the left plus a lead that grows with his speed, so
 *   the view shows where he goes. The scroll goes forward only: a rebound to the left under
 *   FOLLOW.slackM holds the view; a longer one lets it follow him back. The view never goes left of
 *   the launcher view or right of the stage's end.
 * - y: the floor frame (floorFrameCy) holds while his top on the next FOLLOW.predictS of his ballistic path
 *   stays under FOLLOW.riseFrac of the play space over the floor; above it the view rises just enough (the
 *   pedestal), so it starts before he would leave the frame. Falling, it looks at where he will be
 *   FOLLOW.predictS later, so it is down at the floor frame before he lands.
 * It returns the target and its velocity (the follow's feed-forward, so a steady flight has no lag).
 */
export class ScrollTarget {
  constructor() {
    this.maxX = 0;
    this.v = [0, 0];
    this.ready = false;
    // The lead's rule: null for FOLLOW's (the short stages), or {perMps, maxFrac, riseTauS, dropTauS}
    // (LONG: a long course's lead, a share of the width)
    this.leadCfg = null;
    this.leadM = 0;
  }

  reset(com) {
    this.maxX = Number(com?.[0]) || 0;
    this.v = [0, 0];
    this.ready = true;
    this.leadM = 0; // the eased lead of leadCfg (m)
    this.aY = -FOLLOW.g; // a long course: his smoothed vertical acceleration (he starts in free flight)
    this.vyPrev = NaN;
    this.gEff = FOLLOW.g; // the fall that the height's look-ahead takes
    this.prevTx = NaN; // the free target (his place and the lead, before the brace and the clamps)
    this.vxT = 0;
    this.cap = null; // {x, face}: the brace for a wall ahead
    this.fresh = true; // the first update after a reset has no speed yet
    this.yHeld = NaN; // the dead band's target height
    this.yDir = 0; // its way: 1 up, -1 down, 0 not yet
    this.yClock = 0;
    this.yTurnAt = -Infinity;
  }

  /** The face (x) of the first wall his path meets within FOLLOW.braceS, or null. */
  wallAhead(com, vx, vy, walls, floorY, g = FOLLOW.g) {
    if (!walls || !(vx > 1)) return null;
    const R = FOLLOW.braceR;
    const T = FOLLOW.braceS;
    let face = null;
    for (const b of walls) {
      const fx = b.x0 - R;
      if (fx <= com[0]) continue; // only a face ahead of him
      const t = (fx - com[0]) / vx;
      if (t > T) continue;
      const y = Math.max(floorY, com[1] + vy * t - 0.5 * g * t * t);
      if (y < b.y0 - R || y > b.y1 + R) continue;
      if (face == null || b.x0 < face) face = b.x0;
    }
    return face;
  }

  update(com, vel, dt, home, box, walls = null, gScreen = FOLLOW.g) {
    if (!this.ready) this.reset(com);
    const k = dt > 0 ? 1 - Math.exp(-dt / FOLLOW.velTauS) : 0;
    const vx = Number(vel?.[0]) || 0;
    const vyNow = Number(vel?.[1]) || 0;
    // The lead takes the smoother speed; it grows gently and falls fast (a dead stop does not leave
    // the view running on ahead of him, to come back after)
    const kx = vx < this.v[0] && dt > 0 ? 1 - Math.exp(-dt / FOLLOW.leadDropTauS) : k;
    this.v[0] += (vx - this.v[0]) * kx;
    this.v[1] += (vyNow - this.v[1]) * k;
    const w = home.w;
    const h = home.h;
    const topM = Number(home.topM) || 0;
    const x = com[0];
    // x: forward only, with a slack for small rebounds
    let vxT = 0;
    if (x >= this.maxX) {
      this.maxX = x;
      vxT = Math.max(0, vx);
    }
    const anchor = Math.min(this.maxX, x + FOLLOW.slackM);
    if (anchor < this.maxX) vxT = Math.min(0, vx);
    let lead;
    const lc = this.leadCfg;
    if (lc) {
      const want = clamp(lc.perMps * this.v[0], 0, lc.maxFrac * w);
      const tau = want > this.leadM ? lc.riseTauS : lc.dropTauS;
      if (dt > 0) this.leadM += (want - this.leadM) * (1 - Math.exp(-dt / tau));
      lead = this.leadM;
    } else lead = clamp(FOLLOW.leadPerMps * this.v[0], 0, FOLLOW.leadMaxM);
    let tx = anchor + (0.5 - FOLLOW.aimFracX) * w + lead;
    // Forward only: while he goes on (no rebound past the slack), the target does not go back when
    // the lead falls (a stop, a stutter of his drawn motion); he catches up with it instead
    if (anchor >= this.maxX && Number.isFinite(this.prevTx)) tx = Math.max(tx, this.prevTx);
    const txFree = tx;
    const xMax = box?.endless ? Infinity : Math.max(home.cx, box.x1 + 0.5 - 0.5 * w);
    // A wall ahead: the view eases to a stop so that he meets it at FOLLOW.braceFrac of the width (a
    // rebound has room behind him); the brace ends when he gets past the wall (it broke)
    const face = this.wallAhead(com, Number(vel?.[0]) || 0, vyNow, walls, box.y0 + 0.15, gScreen);
    if (face != null) {
      const cx = face - FOLLOW.braceR + (0.5 - FOLLOW.braceFrac) * w;
      if (!this.cap || cx < this.cap.x) this.cap = { x: cx, face };
    }
    if (this.cap && x > this.cap.face + 0.3) this.cap = null;
    let braced = false;
    if (this.cap && tx > this.cap.x) {
      tx = this.cap.x;
      braced = true;
    }
    let clamped = false;
    if (tx <= home.cx) {
      tx = home.cx;
      vxT = 0;
      clamped = true;
    } else if (tx >= xMax) {
      tx = xMax;
      vxT = 0;
      clamped = true;
    }
    // y: the floor frame, and the pedestal on his predicted top
    const floorCy = Number.isFinite(Number(home.floorCy)) ? Number(home.floorCy) : floorFrameCy(box, h);
    // riseFrac of the play space over the floor (in the floor frame, under the top band), and never
    // over the band's high line: there the band takes over at the top of his path and pushes the held
    // view up again after it stopped (a turn: the start zoom's low floor put that line at 0.8)
    const riseY = Math.min(
      box.y0 + FOLLOW.riseFrac * (floorCy + 0.5 * h - topM - box.y0),
      floorCy - 0.5 * h + (FOLLOW.bandHigh - FOLLOW.riseUnderBandFrac) * (h - topM),
    );
    // Rising: the top of his path in the next FOLLOW.predictS; falling: where he will be then (not
    // under the floor), so the view comes down before he lands and stops at the floor frame
    const vy = vyNow;
    // His fall on the screen: g, or less when the server runs behind real time (BoopTrack.gScreen)
    let g = Number(gScreen) > 0 ? Number(gScreen) : FOLLOW.g;
    // A long course (leadCfg): his fall is the one he shows, not g. A fan's updraft or the wings hold
    // him up (2026-12-08: in the Viaduct's fan the view trailed him by g / omega^2, about 1 m, and he
    // rode the top edge): the look-ahead and the feed-forward take his own smoothed acceleration,
    // never more than g down, and up (the updraft lifts him faster) at most LONG.liftG of g
    if (this.leadCfg) {
      if (dt > 0 && Number.isFinite(this.vyPrev)) {
        const aNow = clamp((vyNow - this.vyPrev) / dt, -3 * g, 3 * g);
        this.aY += (aNow - this.aY) * (1 - Math.exp(-dt / LONG.accTauS));
      }
      this.vyPrev = vyNow;
      g = clamp(-this.aY, -LONG.liftG * g, g);
    }
    this.gEff = g;
    const T = FOLLOW.predictS;
    // In the air he falls with g: the look-ahead's own acceleration is the follow's feed-forward too
    // (without it the follow trails a fall by about g / omega^2, then dips under the floor frame)
    const air = com[1] > groundUnder(com[0], com[1], box, walls) + FOLLOW.airM;
    let yLook;
    let vLook;
    let aLook = 0;
    if (vy > 0) {
      const tTop = g > 0 ? Math.min(T, vy / g) : T; // no top in the look-ahead when nothing pulls him down
      yLook = com[1] + vy * tTop - 0.5 * g * tTop * tTop;
      vLook = vy > g * T ? vy - g * T : 0;
      if (vy > g * T && air) aLook = -g;
    } else {
      yLook = Math.max(box.y0, com[1] + vy * T - 0.5 * g * T * T);
      vLook = yLook > box.y0 ? vy - g * T : 0;
      if (yLook > box.y0 && air) aLook = -g;
    }
    let ty = floorCy;
    let vyT = 0;
    let ayT = 0;
    if (yLook > riseY) {
      ty = floorCy + (yLook - riseY);
      vyT = vLook;
      ayT = aLook;
      // The look-ahead never takes Boop himself out of the middle band of the play space
      const play = h - topM;
      const hiCy = com[1] + 0.5 * h - FOLLOW.bandLow * play;
      const loCy = com[1] + 0.5 * h - FOLLOW.bandHigh * play;
      if (ty > hiCy) {
        ty = hiCy;
        vyT = vy;
        ayT = air ? -g : 0;
      } else if (ty < loCy) {
        ty = loCy;
        vyT = vy;
        ayT = air ? -g : 0;
      }
      if (ty <= floorCy) {
        ty = floorCy;
        vyT = 0;
        ayT = 0;
      }
    }
    // The feed-forward in x is the speed of the free target (his place and the lead, smoothed): at a
    // dead stop it falls with the target, so the follow does not push on past him and come back. A
    // held or clamped target has none, and the step when a brace ends (the wall broke) is a jump,
    // not a motion: no spike of the feed-forward
    let vxD = Number.isFinite(this.prevTx) && dt > 0 ? (txFree - this.prevTx) / dt : vxT;
    if (braced || clamped) vxD = 0;
    this.prevTx = txFree;
    const kf = dt > 0 ? 1 - Math.exp(-dt / FOLLOW.ffTauS) : 1;
    this.vxT = braced ? 0 : this.vxT + (vxD - this.vxT) * kf;
    // The first update after a reset has no measured speed (it reads as a rest): its prediction
    // (a fall from rest in the air) is no feed-forward, or the view dips and comes back
    if (this.fresh) {
      this.fresh = false;
      vyT = 0;
      ayT = 0;
    }
    // The dead band (FOLLOW.deadM): the height's target is held, and moves only where the free
    // target pushes past the band round it, so it goes one way at a time. It turns back only when
    // the free target has crossed the whole band, and not within FOLLOW.turnHoldS of its last turn.
    // Down to the floor frame it needs no band (else the view rests above it). Held, it gives no
    // feed-forward: the follow comes to rest on it (critically damped: no turn back).
    this.yFree = ty; // the free target (a read-out for the tests)
    this.yClock += dt;
    if (!Number.isFinite(this.yHeld)) this.yHeld = Number.isFinite(Number(home.cy)) ? Number(home.cy) : ty;
    const lo = ty - FOLLOW.deadM;
    const hi = ty <= floorCy + 1e-6 ? ty : ty + FOLLOW.deadM;
    let want = this.yHeld;
    if (this.yHeld < lo) want = lo;
    else if (this.yHeld > hi) want = hi;
    const way = want > this.yHeld ? 1 : want < this.yHeld ? -1 : 0;
    const turn = way !== 0 && this.yDir !== 0 && way !== this.yDir;
    const upAsHeFalls = way > 0 && air && vy < -FOLLOW.fallNoRiseMps;
    if (way !== 0 && !upAsHeFalls && (!turn || this.yClock - this.yTurnAt >= FOLLOW.turnHoldS)) {
      if (turn) this.yTurnAt = this.yClock;
      this.yDir = way;
      this.yHeld = want;
    }
    if (this.yHeld !== ty) {
      // Held (or on the band's edge): it moves with the free target only while that pushes it
      const pushed = way !== 0 && this.yHeld === want;
      if (!pushed) {
        vyT = 0;
        ayT = 0;
      }
      ty = this.yHeld;
    }
    // While a brace holds, he cannot pass the wall's face: the camera's edge guard takes it as the end
    // of his reach (else it predicts him flying on through the wall and will not let the view brake)
    const wallX = this.cap ? this.cap.face - FOLLOW.braceR : NaN;
    return { x: tx, y: ty, vx: this.vxT, vy: vyT, ay: ayT, wallX };
  }
}

/**
 * The view after a run on a long course: from where the view is, with its own speed and acceleration
 * (``cam``: a ScrollCamera), to Boop at rest in the middle of the width, his centre LONG.restFrac of
 * the height over the bottom, in LONG.settleS. The path is a minimum-jerk curve (a quintic): its
 * place, speed and acceleration go on from the view's at the start and end at rest on him, so the
 * view never jumps, jerks or overshoots (a spring's follow came back 0.2 m). His place is smoothed
 * (LONG.restTauS): a twitch of a limp body does not move the view. It starts only when he is slower
 * than LONG.settleMps (a run that ends in full flight keeps the follow).
 */
export class RestSettle {
  constructor() {
    this.reset();
  }

  reset() {
    this.on = false;
    this.done = false; // the path is over: the view stays on him (the follow's spring)
  }

  /**
   * One frame: ``e`` Boop ({x, y}), ``cam`` the view ({cx, cy, vx, vy, ax, ay}), ``h`` its height.
   * Returns the view's place, speed and acceleration now ({cx, cy, vx, vy, ax, ay}) and ``done``.
   */
  update(e, cam, dt, h) {
    if (!this.on) {
      this.on = true;
      this.t = 0;
      this.p0 = [Number(cam.cx), Number(cam.cy)];
      this.v0 = [Number(cam.vx) || 0, Number(cam.vy) || 0];
      this.a0 = [Number(cam.ax) || 0, Number(cam.ay) || 0];
      this.ex = Number(e.x);
      this.ey = Number(e.y);
    }
    const d = Math.max(0, Number(dt) || 0);
    this.t += d;
    const kE = d > 0 ? 1 - Math.exp(-d / LONG.restTauS) : 0;
    this.ex += (Number(e.x) - this.ex) * kE;
    this.ey += (Number(e.y) - this.ey) * kE;
    const end = [this.ex, this.ey + (0.5 - LONG.restFrac) * h];
    const T = LONG.settleS;
    const u = clamp(this.t / T, 0, 1);
    this.done = u >= 1;
    const out = { done: this.done };
    const keys = [["cx", "vx", "ax"], ["cy", "vy", "ay"]];
    for (let i = 0; i < 2; i++) {
      const [x, v, a] = quinticTo(this.p0[i], this.v0[i], this.a0[i], end[i], u, T);
      out[keys[i][0]] = x;
      out[keys[i][1]] = v;
      out[keys[i][2]] = a;
    }
    return out;
  }
}

/**
 * The minimum-jerk path from (x0, v0, a0) to xE at rest (no speed, no acceleration) over T s, at
 * u = t / T in [0, 1]: [place, speed, acceleration].
 */
export function quinticTo(x0, v0, a0, xE, u, T) {
  const u2 = u * u;
  const u3 = u2 * u;
  const u4 = u3 * u;
  const u5 = u4 * u;
  const D = xE - x0;
  const x = x0 + D * (10 * u3 - 15 * u4 + 6 * u5) + T * v0 * (u - 6 * u3 + 8 * u4 - 3 * u5) + T * T * a0 * (0.5 * u2 - 1.5 * u3 + 1.5 * u4 - 0.5 * u5);
  const v = (D * (30 * u2 - 60 * u3 + 30 * u4)) / T + v0 * (1 - 18 * u2 + 32 * u3 - 15 * u4) + T * a0 * (u - 4.5 * u2 + 6 * u3 - 2.5 * u4);
  const a = (D * (60 * u - 180 * u2 + 120 * u3)) / (T * T) + (v0 * (-36 * u + 96 * u2 - 60 * u3)) / T + a0 * (1 - 9 * u + 18 * u2 - 10 * u3);
  return [x, v, a];
}

/**
 * The flight camera's estimate of Boop's motion (TRACK). His place is his drawn place (the camera
 * follows what the player sees; it never runs on ahead of him). His speed comes from the snapshots'
 * sim times (``snap``, each snapshot once, in every phase), scaled by the server's pace: a drawn
 * place that holds for a late tick and then jumps does not change it. Between two snapshots (a late
 * tick) he goes on as he went, falling with g in the air.
 */
export class BoopTrack {
  constructor() {
    this.pace = 1; // sim s per wall s: kept from flight to flight (the server's own rate)
    this.last = null; // the newest snapshot seen: {sim, wall, x, y}
    this.times = []; // [sim, wall] of the snapshots in TRACK.paceWinS
    this.reset([0, 0]);
  }

  /** A new flight (or a cut): his place, and no speed yet. The pace stays. */
  reset(com) {
    this.x = Number(com?.[0]) || 0;
    this.y = Number(com?.[1]) || 0;
    this.vsx = 0; // his speed in sim time (m per sim s)
    this.vsy = 0;
    this.hasVel = false;
    this.news = false;
    this.quiet = 0; // wall s since the last snapshot
    this.kickT = Infinity; // wall s since the launch's kick
  }

  /**
   * The launch (the page knows its speed and angle): his speed now, before a snapshot shows it
   * (m per sim s). A late first tick leaves the camera moving with him, not at rest: a steep shot
   * then has the view on its way up before he can reach the top band. The snapshots take over.
   */
  kick(vx, vy) {
    if (!Number.isFinite(vx) || !Number.isFinite(vy)) return;
    this.vsx = vx;
    this.vsy = vy;
    this.hasVel = true;
    this.kickT = 0;
  }

  /** A jump of his place (a snapshot with the discontinuity flag): the next snapshot gives no speed. */
  forget() {
    this.last = null;
  }

  /**
   * A snapshot: its sim time, its server time (wall s) and Boop's centre in it. Older ones are skipped.
   * ``maxSpeed``: a faster move is a jump (the Far Field gives its own limit: he is fast there).
   */
  snap(sim, wall, x, y, maxSpeed = TRACK.maxSpeed) {
    const L = this.last;
    if (L && !(sim > L.sim)) {
      // The server started again (its clock went back): a new start
      if (sim < L.sim - 1) {
        this.last = null;
        this.times = [];
      } else return;
    }
    if (L && this.last) {
      const ds = sim - L.sim;
      const vx = (x - L.x) / ds;
      const vy = (y - L.y) / ds;
      // A jump of his place (a new rig, a reset) is no speed
      if (ds <= TRACK.maxGapS && Math.hypot(vx, vy) <= maxSpeed) {
        if (!this.hasVel) {
          this.vsx = vx;
          this.vsy = vy;
          this.hasVel = true;
        } else {
          const k = 1 - Math.exp(-ds / (this.kickT < TRACK.kickS ? TRACK.kickTauS : TRACK.velTauS));
          this.vsx += (vx - this.vsx) * k;
          this.vsy += (vy - this.vsy) * k;
        }
      }
    }
    // The pace: sim time over wall time across the window (the snapshots' own clocks)
    const T = this.times;
    T.push([sim, wall]);
    while (T.length > 2 && wall - T[1][1] >= TRACK.paceWinS) T.shift();
    const dw = wall - T[0][1];
    if (dw >= TRACK.paceMinS) this.pace = clamp((sim - T[0][0]) / dw, 0.1, 2);
    this.last = { sim, wall, x, y };
    this.news = true;
  }

  /**
   * One frame: ``dt`` real s, his drawn place ``drawn`` ([x, y]), ``air``: he is in the air.
   * Returns {x, y, vx, vy} (m, and m per real s).
   */
  frame(dt, drawn, air) {
    const h = clamp(Number(dt) || 0, 0, TRACK.maxDtS);
    this.quiet = this.news ? 0 : this.quiet + h;
    this.kickT += h;
    const flying = this.kickT < TRACK.kickS; // just launched: a stall does not stop him
    // A stall: his drawn place stands still, so the scroll comes to rest with it
    if (!flying && this.quiet > TRACK.coastS + TRACK.coastTicks / (60 * this.pace)) this.vsx *= Math.exp(-h / TRACK.fadeS);
    if (!flying && this.quiet > TRACK.coastYS) this.vsy *= Math.exp(-h / TRACK.fadeS);
    // No snapshot since the last frame (a late tick): in the air he falls on with g
    else if (!this.news && air && this.hasVel) this.vsy -= FOLLOW.g * this.pace * h;
    this.news = false;
    this.x = Number(drawn[0]) || 0;
    this.y = Number(drawn[1]) || 0;
    return { x: this.x, y: this.y, vx: this.vsx * this.pace, vy: this.vsy * this.pace };
  }

  /** His fall on the screen (m/s^2 of real time): g at the server's pace (g / 4 at half pace). */
  get gScreen() {
    return FOLLOW.g * this.pace * this.pace;
  }
}

/**
 * The ground under Boop (world y): the stage's floor, or the top of a solid piece under him (the
 * launch ledge, a shelf). He is in the air (he falls with g) only over FOLLOW.airM above it: in the
 * launcher on a ledge he sits on it.
 */
export function groundUnder(x, y, box, walls = null) {
  let g = Number(box?.y0) || 0;
  for (const b of walls || []) {
    if (x >= b.x0 && x <= b.x1 && b.y1 <= y + 0.05 && b.y1 > g) g = b.y1;
  }
  return g;
}

/**
 * The solid pieces of a stage as world boxes, for the camera's brace (ScrollTarget.wallAhead): the
 * walls, planks, foam and barriers not broken yet; not the bell or the bounce pads.
 */
export function wallBoxes(level, rigX, rigY, broken = []) {
  const out = [];
  for (const p of level?.pieces || []) {
    if (p.kind === "target" || p.kind === "pad") continue;
    if (p.kind === "barrier" && (broken || []).includes(p.key)) continue;
    const half = 0.5 * (Number(p.length) || 0);
    const a = Number(p.angle) || 0;
    const t = 0.5 * (Number(p.params?.w) || (p.kind === "barrier" ? 0.24 : 2 * (Number(p.r) || 0.025)));
    const dx = Math.abs(Math.cos(a)) * half + Math.abs(Math.sin(a)) * t;
    const dy = Math.abs(Math.sin(a)) * half + Math.abs(Math.cos(a)) * t;
    const x = rigX + Number(p.pos[0]);
    const y = rigY + Number(p.pos[1]);
    out.push({ x0: x - dx, x1: x + dx, y0: y - dy, y1: y + dy, key: p.key || "" });
  }
  return out;
}

/** The lowest and the highest of r + v t + q t^2 / 2 over t in [0, H]. */
function reachOver(r, v, q, H) {
  let lo = Math.min(r, r + v * H + 0.5 * q * H * H);
  let hi = Math.max(r, r + v * H + 0.5 * q * H * H);
  if (Math.abs(q) > 1e-9) {
    const t = -v / q;
    if (t > 0 && t < H) {
      const e = r + v * t + 0.5 * q * t * t;
      lo = Math.min(lo, e);
      hi = Math.max(hi, e);
    }
  }
  return [lo, hi];
}

/**
 * One axis of the keep: ``r`` Boop's place from the camera's centre, ``rv`` his speed from the
 * camera's, ``ab`` his own acceleration (gravity in the air), [lo, hi] the keep lines. When, with
 * the camera's command ``a``, he would cross a line within FOLLOW.keepAheadS, the camera takes the
 * acceleration that stops him relative to it at the line (his own plus or minus rv^2 / 2d), and never
 * more than the hard bound. The lag of the acceleration (FOLLOW.accelTauS) is paid for with a margin
 * of rv times the lag.
 * ``toGo``: the follow's target from the camera's centre on this axis. The command eases the view to
 * its target and no further, so it moves him on the page by that much at most (and FOLLOW.keepGoFrac
 * more for the overshoot): when his own drift and that move keep him inside, the command needs no
 * brake. (2026-12-08: the guard took a catch-up command as held for keepAheadS and capped it, so the
 * 2.3 m that the view lost at a long course's launch never came back.) Only on the long courses
 * (keep.catchUp): on the short stages the cap holds the view back from a turn at a rebound.
 */
function keepAxis(a, r, rv, ab, lo, hi, rMax = Infinity, toGo = NaN) {
  const lag = FOLLOW.accelTauS * 1.5;
  const A = FOLLOW.accelMax;
  const [rLo, rHi0] = reachOver(r, rv, ab - a, FOLLOW.keepAheadS);
  const rHi = Math.min(rHi0, Math.max(r, rMax)); // he does not pass a wall in his way (keep.xMax)
  if (Number.isFinite(toGo)) {
    const [dLo, dHi] = reachOver(r, rv, ab, FOLLOW.keepAheadS); // his drift with no command
    const go = Math.abs(toGo) * (1 + FOLLOW.keepGoFrac);
    if (toGo > 0 && a > 0 && rLo < lo && dLo - go - Math.abs(rv) * lag >= lo && Math.min(dHi, Math.max(r, rMax)) <= hi) return a;
    if (toGo < 0 && a < 0 && rHi > hi && Math.min(dHi, Math.max(r, rMax)) + go + Math.abs(rv) * lag <= hi && dLo >= lo) return a;
  }
  if (rHi > hi && rv > 0) {
    const d = hi - r - rv * lag;
    const need = d > 1e-3 ? ab + (rv * rv) / (2 * d) : A;
    if (a < need) return Math.min(A, need);
  } else if (rLo < lo && rv < 0) {
    const d = r - lo + rv * lag;
    const need = d > 1e-3 ? ab - (rv * rv) / (2 * d) : -A;
    if (a > need) return Math.max(-A, need);
  }
  return a;
}

/**
 * The flight camera: a still frame of a fixed size whose centre follows a target with a critically
 * damped spring and a feed-forward of the target's speed. Its acceleration never passes
 * FOLLOW.accelMax and follows its command with the lag FOLLOW.accelTauS, so it never jumps, shakes,
 * rolls or zooms (the size never changes). A cut moves it to a still frame at once (a new stage, the
 * overview, Again: the page hides a cut under a short cross-fade).
 */
export class ScrollCamera {
  constructor() {
    this.cx = 0;
    this.cy = 0;
    this.vx = 0;
    this.vy = 0;
    this.ax = 0;
    this.ay = 0;
    this.w = 10;
    this.h = 5.625;
    this.topM = 0;
    this.yWay = 0; // the way the view last moved in y: 1 up, -1 down
  }

  cut(frame) {
    this.cx = frame.cx;
    this.cy = frame.cy;
    this.w = frame.w;
    this.h = frame.h;
    this.topM = Number(frame.topM) || 0;
    this.vx = 0;
    this.vy = 0;
    this.ax = 0;
    this.ay = 0;
    this.yWay = 0;
  }

  /**
   * Follow ``target`` ({x, y, vx, vy}) for ``dt`` s; the size never changes. ``keep``: Boop's place,
   * speed and acceleration in y and the lowest his centre goes ({x, y, vx, vy, ay, floorY}, optional;
   * ay = -g while he is in the air). The follow's command stays under FOLLOW.accelSoft; near an
   * edge, when he closes on it, the camera brakes or speeds up just enough that he stops short of the
   * keep line (up to FOLLOW.accelMax): he never leaves the frame, and the camera never jumps.
   */
  step(target, dt, keep = null) {
    if (!(dt > 0)) return;
    const n = Math.max(1, Math.ceil(dt / (1 / 240)));
    const h = dt / n;
    const kA = 1 - Math.exp(-h / FOLLOW.accelTauS);
    const wx = FOLLOW.omegaX;
    const wy = FOLLOW.omegaY;
    const tvx = Number(target.vx) || 0;
    const tvy = Number(target.vy) || 0;
    let kx = keep ? Number(keep.x) : NaN;
    let ky = keep ? Number(keep.y) : NaN;
    const kvx = keep ? Number(keep.vx) || 0 : 0;
    let kvy = keep ? Number(keep.vy) || 0 : 0;
    const kay = keep ? Number(keep.ay) || 0 : 0; // his own acceleration in y (-g in the air)
    const kFloor = keep ? Number(keep.floorY) : NaN; // the lowest his centre goes (on the floor)
    const minCy = keep && keep.minCy != null ? Number(keep.minCy) : NaN; // the floor frame's centre
    // The end of his reach in x: a wall in his way while the brace holds (the target's wallX)
    const xWall = keep && keep.xMax != null ? Number(keep.xMax) : Number(target.wallX);
    const xMaxK = Number.isFinite(xWall) ? xWall : Infinity;
    for (let i = 0; i < n; i++) {
      let axc = wx * wx * (target.x - this.cx) + 2 * FOLLOW.dampX * wx * (tvx - this.vx);
      // The scroll goes forward only: while the target holds or goes forward, the view's stop eases
      // to zero speed and does not overshoot and turn back; stopped up to FOLLOW.holdBackM past the
      // target, it stays. While a brace holds (a wall ahead), it stays wherever it stopped: he stops
      // at the wall, or breaks it and goes on. A longer overshoot with no brace (a dead stop from a
      // high speed) settles back in one slow move. The target going back (a long rebound past the
      // slack, the lead falling) or the edge guard may also turn it.
      const braced = Number.isFinite(Number(target.wallX));
      let noBack = tvx >= 0 && this.vx >= 0 && (braced || this.cx - target.x < FOLLOW.holdBackM);
      let ayc = wy * wy * (target.y - this.cy) + 2 * wy * (tvy - this.vy) + (Number(target.ay) || 0);
      // The height does not turn back either. A held target (the dead band: no speed and no
      // acceleration of its own) that lies behind the view's last way (the view trails it, and the
      // feed-forward carried it on past the top of his path) stops the view there, and it stays
      // while the target holds: it does not come back to it. Before, the view came back 2 cm at the
      // top of a lob at 16 frames a second: a turn, and a shake (2026-12-07)
      const heldY = tvy === 0 && !(Number(target.ay) || 0);
      let stayY = heldY && this.yWay !== 0 && (target.y - this.cy) * this.yWay < 0;
      if (stayY) ayc = -this.vy / FOLLOW.holdStopS;
      const ayStay = ayc;
      // The follow's own bound, on each axis alone: a hard brake in x does not hold back the height's
      // follow (which would then catch up late and turn); the hard bound below is on the whole
      axc = clamp(axc, -FOLLOW.accelSoft, FOLLOW.accelSoft);
      ayc = clamp(ayc, -FOLLOW.accelSoft, FOLLOW.accelSoft);
      if (Number.isFinite(kx) && Number.isFinite(ky)) {
        const front = clamp(FOLLOW.keepM + FOLLOW.keepFrontS * Math.abs(kvx), FOLLOW.keepM, FOLLOW.keepFrontFrac * this.w);
        const hiX = 0.5 * this.w - (kvx > 0 ? front : FOLLOW.keepM);
        const loX = -0.5 * this.w + (kvx < 0 ? front : FOLLOW.keepM);
        const hiY = 0.5 * this.h - this.topM - FOLLOW.keepTopM;
        // He cannot fall through the floor: a bottom line under it needs no keep
        let loY = -0.5 * this.h + FOLLOW.keepBottomM;
        if (Number.isFinite(kFloor) && this.cy + loY < kFloor) loY = -Infinity;
        if (noBack) axc = Math.max(axc, -this.vx / FOLLOW.holdStopS);
        const ax0 = axc;
        // keep.catchUp (a long course): the guard lets the follow catch up with its target (keepAxis toGo)
        const toGo = keep.catchUp ? target.x - this.cx : NaN;
        axc = keepAxis(axc, kx - this.cx, kvx - this.vx, 0, loX, hiX, xMaxK - this.cx, toGo);
        if (axc < ax0) noBack = false; // the edge guard wants him kept in: it may turn the view
        ayc = keepAxis(ayc, ky - this.cy, kvy - this.vy, kay, loY, hiY);
        if (ayc !== ayStay) stayY = false; // the edge guard wants him kept in: it may turn the view
        kx = Math.min(kx + kvx * h, Math.max(kx, xMaxK));
        ky += kvy * h + 0.5 * kay * h * h;
        kvy += kay * h;
      }
      // The floor frame is the lowest the view goes: coming down fast with him, it brakes late and
      // hard enough to stop there (an early brake would let him fall out of the bottom)
      if (Number.isFinite(minCy) && this.vy < 0) {
        const d = this.cy - minCy + this.vy * FOLLOW.accelTauS * 1.5;
        if (d <= 0.02) {
          // At the floor frame: a drift down stops in FOLLOW.floorStopS (not with a jolt)
          ayc = Math.max(ayc, Math.min(FOLLOW.accelMax, -this.vy / FOLLOW.floorStopS));
        } else {
          const need = (this.vy * this.vy) / (2 * d);
          if (need >= FOLLOW.floorBrakeFrac * FOLLOW.accelMax && ayc < need) ayc = Math.min(FOLLOW.accelMax, need);
        }
      }
      if (ayc !== ayStay) stayY = false; // and so may the floor frame's brake
      const mh = Math.hypot(axc, ayc);
      if (mh > FOLLOW.accelMax) {
        axc *= FOLLOW.accelMax / mh;
        ayc *= FOLLOW.accelMax / mh;
      }
      if (noBack && !(Number.isFinite(kx) && Number.isFinite(ky))) axc = Math.max(axc, -this.vx / FOLLOW.holdStopS);
      this.ax += (axc - this.ax) * kA;
      this.ay += (ayc - this.ay) * kA;
      const vx0 = this.vx;
      this.vx += this.ax * h;
      if (noBack && vx0 >= 0 && this.vx < 0) {
        // The lagged acceleration would carry it past zero: it stops there
        this.vx = 0;
        this.ax = Math.max(0, this.ax);
      }
      const vy0 = this.vy;
      this.vy += this.ay * h;
      if (stayY && vy0 * this.vy <= 0) {
        // The lagged acceleration would carry it past zero: it stops there
        this.vy = 0;
        this.ay = 0;
      }
      if (Math.abs(this.vy) > 0.01) this.yWay = this.vy > 0 ? 1 : -1;
      this.cx += this.vx * h;
      this.cy += this.vy * h;
    }
  }

  /** The view on a path of its own (RestSettle): its place, speed and acceleration; the size never changes. */
  place(p) {
    this.cx = p.cx;
    this.cy = p.cy;
    this.vx = p.vx;
    this.vy = p.vy;
    this.ax = p.ax;
    this.ay = p.ay;
    if (Math.abs(this.vy) > 0.01) this.yWay = this.vy > 0 ? 1 : -1;
  }

  get frame() {
    return { cx: this.cx, cy: this.cy, w: this.w, h: this.h, topM: this.topM };
  }
}

/**
 * The planning view (the room phase, before a launch): the player looks over the stage. A press on
 * Boop or the launcher aims and brings the view back to the play view at the same zoom; a drag in
 * open space pans (the stage moves with the pointer); the wheel zooms round the pointer, and during
 * the aim round the launcher (it keeps its place on the page, so a full pull keeps its room); A/D,
 * W/S or the arrows pan; Space or the button "Back to Boop" brings it back. Only the player moves it:
 * the wheel, the keys and the way back ease in and out (critically damped: no overshoot, no shake), a
 * drag follows the pointer, and it never rolls. Its zoom goes from the play view out to PLAN.outFrac
 * times the whole stage (the stage and air round it); the zoom stays as the player put it, through
 * the launch and the flight (the flight camera takes ``homeW``), and onto the next run and stage. It
 * stays over the stage: never under the floor frame, never past the stage's ends (docs/RANGE.md
 * section 8).
 */
export const PLAN = Object.freeze({
  hitM: 0.7, // m: a press this near Boop's centre or the launcher's seat aims (else it pans)
  hitPx: 56, // and never nearer than this many CSS px (a view zoomed far out)
  dragPx: 6, // a press in open space pans only after this move: a click does nothing
  wheelStep: 1.2, // the zoom of one notch of the wheel (100 px of deltaY): wider down, closer up
  keyPanFrac: 0.9, // a held key pans this share of the view's width a second
  omega: 12, // rad/s: the view eases to where the player put it (95 percent in 0.4 s)
  edgeM: 0.5, // m: the view shows at most this much past the stage's ends and its top
  awayM: 0.02, // m (in the play view; wider views in proportion): further from it, it is away (the button shows)
  outFrac: 1.6, // the widest view: this many times the whole stage's width (the overview's)
  airM: 1.0, // m: and at least this much air over the stage's top under the page's band
});

/**
 * The widest view of a stage's frames (stageFrames): the whole stage and air round it. It is
 * PLAN.outFrac times the overview's width, and wider when the stage is tall: the play view scales
 * round Boop's seat, so its top under the band rises in proportion, up to the stage's top and
 * PLAN.airM over it (stage 1's 6.3 m post at 1920x1080 needs 2.54 times the play view's width).
 */
export function planWMax(f) {
  const L = f.launcher;
  let w = Math.max(L.w, PLAN.outFrac * (Number(f.overview?.w) || 0));
  const ay = f.anchor ? f.anchor[1] : L.cy;
  const up = L.cy + 0.5 * L.h - L.topM - ay; // the play space over Boop's seat in the play view (m)
  const top = Number(f.box?.y1);
  if (up > 0 && Number.isFinite(top)) w = Math.max(w, (L.w * (top + PLAN.airM - ay)) / up);
  return w;
}

export class PlanView {
  constructor() {
    this.f = null; // the stage's frames (stageFrames): f.launcher is the play view
    this.cx = 0; // the view shown: its centre and width (m)
    this.cy = 0;
    this.w = 1;
    this.vx = 0;
    this.vy = 0;
    this.vw = 0;
    this.gx = 0; // where the player put it
    this.gy = 0;
    this.gw = 1;
    // The player's zoom: the width of the view over the play view's (1: the play view). null: the
    // stage's start zoom (startZoom), until the player turns the wheel
    this.zr = null;
  }

  /** The play view now (Again, a launch): the next frames cut to it, at the player's zoom. */
  clear() {
    this.f = null;
  }

  /** A stage opens (a new stage, the Range on): the next frames cut to the play view at its start zoom. */
  open() {
    this.f = null;
    this.zr = null;
  }

  /**
   * The stage's frames ({launcher, overview, box, anchor}), each frame. New ones after ``clear`` cut
   * to the play view at the player's zoom. New ones for a new window size keep a view that is away
   * (in its new limits), and a view at the play view stays on it.
   */
  setStage(f) {
    if (!f || f === this.f) return;
    const atHome = !this.f || !this.away;
    this.f = f;
    this.zr = clamp(this.zr ?? f.start ?? 1, 1, this.wMax / f.launcher.w);
    if (atHome) {
      this.cut();
      return;
    }
    this.gw = clamp(this.gw, f.launcher.w, this.wMax);
    this.w = clamp(this.w, f.launcher.w, this.wMax);
    this.clampGoal();
    [this.cx, this.cy] = this.clampAt(this.w, this.cx, this.cy);
  }

  /** The play view ``w`` m wide (homeFrame). */
  home(w) {
    return homeFrame(this.f, w);
  }

  /** The width of the play view at the player's zoom (m): the flight keeps it. */
  widthFor(f) {
    return clamp((this.zr ?? f.start ?? 1) * f.launcher.w, f.launcher.w, planWMax(f));
  }

  get homeW() {
    return this.f ? this.widthFor(this.f) : 0;
  }

  /** At once to the play view at the player's zoom, with no speed. */
  cut() {
    if (!this.f) return;
    const w = this.homeW;
    const H = this.home(w);
    this.cx = this.gx = H.cx;
    this.cy = this.gy = H.cy;
    this.w = this.gw = w;
    this.vx = this.vy = this.vw = 0;
  }

  /** The zoom stays where it is now (a launch: no zoom goes on after the release). */
  hold() {
    if (!this.f) return;
    this.gw = this.w;
    this.vw = 0;
    this.zr = this.w / this.f.launcher.w;
  }

  /** Ease back to the play view, at the zoom the player chose. */
  goHome() {
    if (!this.f) return;
    const H = this.home(this.gw);
    this.gx = H.cx;
    this.gy = H.cy;
  }

  /**
   * Ease down to the floor frame, when the view is over it. The Build step: a toy stands on the
   * track, and the play view of a launcher on a tower shows no track (stage 6) or has it under the
   * tray (stage 5). The player caused it: a toy picked from the tray. "Back to Boop" is the way back.
   */
  toFloor() {
    if (!this.f) return;
    const fy = Number(this.home(this.gw).floorCy);
    if (Number.isFinite(fy) && fy < this.gy - PLAN.awayM) this.gy = fy;
    this.clampGoal();
  }

  /** The view (or where it goes) is not on the play view at its own width (a pan, a zoom round the pointer). */
  get away() {
    if (!this.f) return false;
    const L = this.f.launcher;
    const off = (x, y, w) => {
      const H = this.home(w);
      const tol = PLAN.awayM * Math.max(1, w / L.w);
      return Math.abs(x - H.cx) > tol || Math.abs(y - H.cy) > tol;
    };
    return off(this.cx, this.cy, this.w) || off(this.gx, this.gy, this.gw);
  }

  /** The widest view: PLAN.outFrac times the whole stage (the overview), never narrower than the play view. */
  get wMax() {
    return planWMax(this.f);
  }

  /**
   * The limits of the centre of a view ``w`` wide: [x0, x1, y0, y1]. It never goes under the floor
   * frame or past the stage's ends (PLAN.edgeM), and the play view at that width is always inside.
   */
  limits(w) {
    const L = this.f.launcher;
    const B = this.f.box;
    const k = w / L.w;
    const h = L.h * k;
    const top = L.topM * k;
    const H = this.home(w);
    const x0 = Math.min(H.cx, B.x0 - PLAN.edgeM + 0.5 * w);
    const x1 = B.endless ? Infinity : Math.max(H.cx, B.x1 + PLAN.edgeM - 0.5 * w);
    const y0 = Math.min(H.cy, H.floorCy);
    // A view taller than the stage stands on the floor frame
    const y1 = Math.max(H.cy, B.y1 + PLAN.edgeM + top - 0.5 * h);
    return [x0, Math.max(x0, x1), y0, Math.max(y0, y1)];
  }

  clampAt(w, x, y) {
    const [x0, x1, y0, y1] = this.limits(w);
    return [clamp(x, x0, x1), clamp(y, y0, y1)];
  }

  clampGoal() {
    [this.gx, this.gy] = this.clampAt(this.gw, this.gx, this.gy);
  }

  /** A drag in open space: the pointer moved (dxPx, dyPx) CSS px on a canvas ``pxW`` wide. */
  drag(dxPx, dyPx, pxW) {
    if (!this.f) return;
    const m = this.w / Math.max(1, Number(pxW) || 1);
    const dx = -dxPx * m;
    const dy = dyPx * m;
    // The view shown and its goal move together: the stage stays under the pointer, and a zoom on
    // its way goes on
    const [cx, cy] = this.clampAt(this.w, this.cx + dx, this.cy + dy);
    this.gx += cx - this.cx;
    this.gy += cy - this.cy;
    this.cx = cx;
    this.cy = cy;
    this.clampGoal();
  }

  /** The width after ``steps`` notches of the wheel (more than 0: wider), in the zoom's limits. */
  _wheelW(steps) {
    return clamp(this.gw * Math.pow(PLAN.wheelStep, steps), this.f.launcher.w, this.wMax);
  }

  /**
   * The wheel before the press: ``steps`` notches (more than 0: wider) round the point (u, v) of the
   * canvas (0 to 1 from its top left). The point under the pointer stays under it.
   */
  zoom(steps, u = 0.5, v = 0.5) {
    if (!this.f || !Number.isFinite(steps) || steps === 0) return;
    const L = this.f.launcher;
    const a = L.w / L.h;
    const w1 = this._wheelW(steps);
    const px = this.cx + (u - 0.5) * this.w;
    const py = this.cy + (0.5 - v) * (this.w / a);
    this.gw = w1;
    this.zr = w1 / L.w;
    this.gx = px - (u - 0.5) * w1;
    this.gy = py - (0.5 - v) * (w1 / a);
    this.clampGoal();
  }

  /**
   * The wheel during the aim: ``steps`` notches round the launcher. The view goes to the play view
   * at the new width, so the launcher and Boop keep their place on the page (the pull keeps its room).
   */
  zoomHome(steps) {
    if (!this.f || !Number.isFinite(steps) || steps === 0) return;
    const w1 = this._wheelW(steps);
    const H = this.home(w1);
    this.gw = w1;
    this.zr = w1 / this.f.launcher.w;
    this.gx = H.cx;
    this.gy = H.cy;
  }

  /** Held keys for ``dt`` s: kx and ky each -1, 0 or 1 (1: the view goes right, up). */
  keys(kx, ky, dt) {
    if (!this.f || !(dt > 0)) return;
    const d = PLAN.keyPanFrac * this.gw * Math.min(dt, 0.1);
    this.gx += kx * d;
    this.gy += ky * d;
    this.clampGoal();
  }

  /** One frame of ``dt`` s: the view eases to the goal. Returns its frame. */
  step(dt) {
    if (!this.f) return null;
    const h = Math.min(Number(dt) || 0, 0.1);
    [this.cx, this.vx] = stepDamped(this.cx, this.vx, this.gx, PLAN.omega, h);
    [this.cy, this.vy] = stepDamped(this.cy, this.vy, this.gy, PLAN.omega, h);
    [this.w, this.vw] = stepDamped(this.w, this.vw, this.gw, PLAN.omega, h);
    // Never under the floor frame (a zoom out at the floor on its way; a view on the play view's
    // line rides on it: no stop there)
    const lo = this.limits(this.w)[2];
    if (this.cy < lo - 1e-6) {
      this.cy = lo;
      this.vy = Math.max(0, this.vy);
    }
    return this.frame;
  }

  get frame() {
    const H = this.f?.launcher;
    if (!H) return null;
    const h = (this.w * H.h) / H.w;
    return { cx: this.cx, cy: this.cy, w: this.w, h, topM: (H.topM / H.h) * h };
  }
}

/**
 * A press at ``pt`` (world, Boop's plane) in a view ``frame`` on a canvas ``pxW`` CSS px wide: on
 * Boop or the launcher (each of ``points``, world [x, y]) it aims, else it pans. The view's own
 * frame maps the canvas to Boop's plane (the camera looks straight at it).
 */
export function pressAims(pt, points, frame, pxW) {
  if (!pt || !frame) return false;
  const r = Math.max(PLAN.hitM, (PLAN.hitPx * frame.w) / Math.max(1, Number(pxW) || 1));
  return (points || []).some((p) => p && Math.hypot(pt[0] - p[0], pt[1] - p[1]) <= r);
}

/**
 * The point (u, v) of the canvas (0 to 1 from its top left) on Boop's plane in a view ``frame`` (the
 * camera looks straight at the frame's centre: range_mode's camera override).
 */
export function frameAt(frame, u, v) {
  return [frame.cx + (u - 0.5) * frame.w, frame.cy + (0.5 - v) * frame.h];
}

/**
 * The Range's sound rule (the owner: crisp, not spammy): Boop's contact sounds of one run are one
 * landing thump and at most two fading bounces. A contact in the first ``armS`` after the launch
 * is the launcher's (its own sound covers it). No contact sound at the launcher, while he rolls
 * and settles, or once the run card is up. The air whoosh plays at ``airScale`` (-14 dB) and the
 * stretch creak at ``stretchScale`` (-12 dB), in flight only (rangeLoopLevels).
 */
export const RANGE_SOUND = Object.freeze({
  firstMinSpeed: 1.5, // m/s: the landing
  bounceMinSpeed: 2.5, // m/s: a bounce after it
  gapS: 0.25,
  maxPerRun: 3,
  bounceDb: [0, -5, -9],
  armS: 0.2,
  airScale: 0.2,
  stretchScale: 0.25, // the stretch creak in flight (-12 dB)
});

/**
 * Where each launcher rests on a stage it has not fired on yet (degrees). After a launch it rests
 * at the last aim of that stage and that launcher, so a stage never takes over another's angle.
 */
export const REST_DEG = Object.freeze({ sling: 30, cannon: 10 });

/** The rest angle of a launcher on a stage: its last aim there, else REST_DEG. */
export function restAngleFor(rests, level, launcher) {
  const v = Number(rests?.[`${level}|${launcher}`]);
  return Number.isFinite(v) ? v : REST_DEG[launcher] ?? REST_DEG.sling;
}

/**
 * Where Boop sits in each launcher before the launch (server/range_world.py SEAT_*, one home: the
 * page takes HELLO.range.seat and falls back to these numbers). The launch starts from this seat,
 * so the page draws him where the push begins.
 * - sling: upright in the pouch between the prongs, his centre ``sit_m`` over the pouch; the pull
 *   draws the pouch back along the aim line by the band's stroke x pull.
 * - cannon: head first in the open trough, his centre ``seat_m`` in front of the barrel's pivot; the
 *   charge draws the plate and Boop back by the stroke x pull; the barrel rises on its post
 *   (cannonLift) so that it stays over the ledge.
 */
export const SEAT = Object.freeze({
  sling: Object.freeze({ pouch: [0.0, 0.55], sit_m: 0.12 }),
  cannon: Object.freeze({ pivot: [-0.05, 0.3], seat_m: 0.1, back_m: 0.5, front_m: 0.28, radius_m: 0.24, margin_m: 0.03 }),
  clear_m: 0.02,
  com_h_m: 0.2043,
});

/** Shared 3D launcher geometry constants matching server/range_seat.py (single source of truth). */
export const SLING_FORK = Object.freeze({
  tip_x: 0.24,
  tip_y: 0.72,
  tip_z: 0.27,
  base_x: 0.24,
  base_z: 0.29,
  crotch_y: 0.26,
});

export const SLING_POUCH = Object.freeze({
  w_z: 0.138,
  h_bot: 0.126,
  h_top: 0.088,
  cz_rest: 0.048,
  cz_pull: 0.032,
  cbot_rest: 0.054,
  cbot_pull: 0.022,
  ctop_rest: 0.010,
  ctop_pull: 0.010,
  sag_rest: 0.016,
  sag_pull: 0.042,
  thick: 0.014,
  back_rest: 0.096,
  back_pull: 0.082,
  spine_off: -0.046,
  rest_tilt_deg: 24.0,
  lean_pull_full: 0.50,
  lug_v: 0.010,
  body_yaw_deg: 74.0,
  head_turn_deg: -16.0,
});

export const CANNON_RIG = Object.freeze({
  plate_off: 0.200,
  plate_thick: 0.048,
  plate_r: 0.186,
  inner_r: 0.228,
  breech_pad: 0.04,
});
// The page's own timing of the launch beats (render only; the push itself is the server's)
export const CANNON = Object.freeze({ recoilM: 0.08, recoilOutS: 0.05, recoilBackS: 0.2, smoke: 7 });

function seatOf(seat) {
  return {
    sling: { ...SEAT.sling, ...(seat?.sling || {}) },
    cannon: { ...SEAT.cannon, ...(seat?.cannon || {}) },
    fork: { ...SLING_FORK, ...(seat?.fork || {}) },
    pouch: { ...SLING_POUCH, ...(seat?.pouch || {}) },
    cannon_rig: { ...CANNON_RIG, ...(seat?.cannon_rig || {}) },
    clear_m: Number.isFinite(Number(seat?.clear_m)) ? Number(seat.clear_m) : SEAT.clear_m,
    com_h_m: Number.isFinite(Number(seat?.com_h_m)) ? Number(seat.com_h_m) : SEAT.com_h_m,
  };
}

/** Parametric 3D cradle pouch dimensions & curvatures at ``pull`` in [0, 1] (matches server/range_seat.py). */
export function pouchParamsAt(seat, pull, sagScale = 1) {
  const P = seatOf(seat).pouch;
  const p = clamp(Number(pull) || 0, 0, 1);
  const ss = Number.isFinite(Number(sagScale)) ? Number(sagScale) : 1;
  return {
    w_z: P.w_z,
    h_bot: P.h_bot,
    h_top: P.h_top,
    cz: P.cz_rest + P.cz_pull * p,
    cbot: P.cbot_rest + P.cbot_pull * p,
    ctop: P.ctop_rest + P.ctop_pull * p,
    sag: (P.sag_rest + P.sag_pull * p) * ss,
    thick: P.thick,
    lug_v: P.lug_v,
  };
}

/** Exact inner cradle surface u(v, z) and partial derivatives matching server/range_seat.py:pouch_inner_u. */
export function pouchInnerU(v, z, prm) {
  const w_z = prm.w_z;
  const h_bot = prm.h_bot;
  const h_top = prm.h_top;
  const cz = prm.cz;
  const cbot = prm.cbot;
  const ctop = prm.ctop;
  const sag = prm.sag;
  const zn = clamp(z / w_z, -1, 1);
  const v_bot = clamp(-v / h_bot, 0, 1);
  const v_top = clamp(v / h_top, 0, 1);
  const vn = v < 0 ? clamp(v / h_bot, -1, 0) : clamp(v / h_top, 0, 1);
  const hp = 0.5 * Math.PI;
  const cv = Math.cos(hp * vn);
  const sv = Math.sin(hp * vn);
  const cz_c = Math.cos(hp * zn);
  const sz_c = Math.sin(hp * zn);
  const u = cz * zn * zn + cbot * v_bot * v_bot + ctop * v_top * v_top - sag * cv * cz_c;
  const du_dz = Math.abs(z) <= w_z ? (2 * cz / w_z) * zn + sag * cv * (hp / w_z) * sz_c : 0;
  const dv_scale = v < 0 ? 1 / h_bot : 1 / h_top;
  const in_v = v >= -h_bot && v <= h_top;
  const du_dv_q = v < 0 ? (-2 * cbot / h_bot) * v_bot : (2 * ctop / h_top) * v_top;
  const du_dv = in_v ? du_dv_q + sag * cz_c * (hp * dv_scale) * sv : 0;
  return { u, du_dv, du_dz };
}

/**
 * Exact 3D Sling pouch frame, fork tips, and band lugs in launcher-local coordinates
 * (1:1 match with server/range_seat.py:sling_rig_frame).
 * ``opts``: { dOverride (m along aim from rest pouch, signed), sagScale, leanOverride }.
 */
export function slingRigFrame(seat, angleDeg, pull, drawM, opts = {}) {
  const S = seatOf(seat);
  const P = S.pouch;
  const F = S.fork;
  const p = clamp(Number(pull) || 0, 0, 1);
  const a = (Number(angleDeg) * Math.PI) / 180;
  const ux = Math.cos(a);
  const uy = Math.sin(a);
  const d = opts.dOverride != null ? Number(opts.dOverride) : -Math.max(0, Number(drawM) || 0) * p;
  const sx = S.sling.pouch[0] + ux * d;
  const sy = Math.max(S.sling.pouch[1] + uy * d + S.sling.sit_m, S.com_h_m + S.clear_m);
  const lean = opts.leanOverride != null ? clamp(Number(opts.leanOverride), 0, 1) : smooth01(p / Math.max(1e-6, P.lean_pull_full));
  const t0 = (P.rest_tilt_deg * Math.PI) / 180;
  const nx = (1 - lean) * Math.cos(t0) + lean * ux;
  const ny = (1 - lean) * Math.sin(t0) + lean * uy;
  const nl = Math.hypot(nx, ny) || 1;
  const eu = [nx / nl, ny / nl, 0];
  const ev = [-eu[1], eu[0], 0];
  const ez = [0, 0, 1];
  const backOff = P.back_rest * (1 - lean) + P.back_pull * lean;
  const origin = [
    sx - backOff * eu[0] + P.spine_off * ev[0],
    sy - backOff * eu[1] + P.spine_off * ev[1],
    0,
  ];
  const prm = pouchParamsAt(seat, p, opts.sagScale ?? 1);
  const lugs = [-prm.w_z, prm.w_z].map((lz) => {
    const lu = pouchInnerU(prm.lug_v, lz, prm).u;
    return [
      origin[0] + lu * eu[0] + prm.lug_v * ev[0],
      origin[1] + lu * eu[1] + prm.lug_v * ev[1],
      lz,
    ];
  });
  const tips = [
    [F.tip_x, F.tip_y, -F.tip_z],
    [F.tip_x, F.tip_y, F.tip_z],
  ];
  // Inner cup contact centre (for test hook & look anchoring)
  const cupU = pouchInnerU(0, 0, prm).u;
  const cupCenter = [origin[0] + (cupU + 0.04) * eu[0], origin[1] + (cupU + 0.04) * eu[1], 0];
  return {
    launcher: "sling",
    seat: [sx, sy],
    origin,
    cupCenter,
    eu,
    ev,
    ez,
    lean,
    params: prm,
    lugs,
    tips,
    fork: F,
  };
}

/**
 * Exact 3D Spring Cannon barrel frame and piston plate face in launcher-local coordinates
 * (1:1 match with server/range_seat.py:cannon_rig_frame).
 */
export function cannonRigFrame(seat, angleDeg, pull, drawM, opts = {}) {
  const S = seatOf(seat);
  const C = S.cannon;
  const R = S.cannon_rig;
  const p = clamp(Number(pull) || 0, 0, 1);
  const a = (Number(angleDeg) * Math.PI) / 180;
  const ux = Math.cos(a);
  const uy = Math.sin(a);
  const lift = cannonLift(angleDeg, S);
  const pivot = [C.pivot[0], C.pivot[1] + lift, 0];
  const eu = [ux, uy, 0];
  const ev = [-uy, ux, 0];
  const ez = [0, 0, 1];
  const d = Math.max(0, Number(drawM) || 0) * p;
  const seatR = C.seat_m - d;
  const plateX = opts.plateXOverride != null ? Number(opts.plateXOverride) : seatR - R.plate_off;
  const origin = [pivot[0] + plateX * ux, pivot[1] + plateX * uy, 0];
  const coilStart = -C.back_m + R.breech_pad;
  const coilEnd = Math.max(coilStart + 0.02, plateX - R.plate_thick);
  return {
    launcher: "cannon",
    seat: [pivot[0] + ux * seatR, pivot[1] + uy * seatR],
    pivot,
    lift,
    angleRad: a,
    origin,
    eu,
    ev,
    ez,
    seatR,
    plateX,
    plateThick: R.plate_thick,
    plateR: R.plate_r,
    innerR: R.inner_r,
    backM: C.back_m,
    frontM: C.front_m,
    coilStart,
    coilEnd,
  };
}

/**
 * Sample ``nSegs + 1`` 3D centreline points along a sling band from ``tip`` to ``lug`` with optional
 * gravity catenary slack (``sagM``), high-pull tremble (``trembleM``), and post-release whip wave.
 * Endpoints remain strictly locked to ``tip`` and ``lug``.
 */
export function bandCurvePoints(tip, lug, opts = {}) {
  const n = Math.max(2, Math.round(Number(opts.nSegs) || 12));
  const sagM = Number(opts.sagM) || 0;
  const trembleM = Number(opts.trembleM) || 0;
  const whipAmp = Number(opts.whipAmp) || 0;
  const whipPhase = Number(opts.whipPhase) || 0;
  const dx = lug[0] - tip[0];
  const dy = lug[1] - tip[1];
  const dz = lug[2] - tip[2];
  const xyLen = Math.hypot(dx, dy) || 1;
  // Unit perpendicular in the play plane (x, y)
  const px = -dy / xyLen;
  const py = dx / xyLen;
  const pts = [];
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const arch = 4 * t * (1 - t); // 0 at ends, 1 at midpoint
    const sWave = whipAmp ? whipAmp * Math.sin(Math.PI * t) * Math.sin(2 * Math.PI * t + whipPhase) : 0;
    const lat = trembleM * arch + sWave;
    pts.push([
      tip[0] + dx * t + px * lat,
      tip[1] + dy * t - sagM * arch + py * lat,
      tip[2] + dz * t,
    ]);
  }
  return pts;
}

/** The lowest point of the cannon's barrel under its pivot (m, negative: below the pivot) at an aim. */
export function cannonLowest(angleDeg, seat = SEAT) {
  const c = seatOf(seat).cannon;
  const a = (Number(angleDeg) * Math.PI) / 180;
  const s = Math.sin(a);
  return Math.min(-c.back_m * s, c.front_m * s) - c.radius_m * Math.abs(Math.cos(a));
}

/** How far the cannon's pivot goes up at an aim so that the barrel stays over the ledge (m). */
export function cannonLift(angleDeg, seat = SEAT) {
  const c = seatOf(seat).cannon;
  return Math.max(0, c.margin_m - (c.pivot[1] + cannonLowest(angleDeg, seat)));
}

/**
 * Boop's seat (server/range_world.py seat_pose): {x, y} of his centre from the launch point and his
 * turn ``rot`` (rad). ``drawM``: the launcher's stroke (a full pull draws him back by all of it).
 */
export function seatPose(seat, launcher, angleDeg, pull, drawM) {
  const S = seatOf(seat);
  const a = (Number(angleDeg) * Math.PI) / 180;
  const ux = Math.cos(a);
  const uy = Math.sin(a);
  const d = Math.max(0, Number(drawM) || 0) * clamp(Number(pull) || 0, 0, 1);
  if (launcher === "cannon") {
    const c = S.cannon;
    const r = c.seat_m - d;
    const px = c.pivot[0];
    const py = c.pivot[1] + cannonLift(angleDeg, seat);
    return { x: px + ux * r, y: py + uy * r, rot: a - Math.PI / 2 };
  }
  const c = S.sling;
  return { x: c.pouch[0] - ux * d, y: Math.max(c.pouch[1] - uy * d + c.sit_m, S.com_h_m + S.clear_m), rot: 0 };
}

/**
 * The launch beats on the page (render only; docs/RANGE.md section 5). Boop sits in the launcher
 * from the first frame of a stage, the pull squashes him into the pouch or against the plate, and
 * after the release the empty pouch whips past the fork and the cannon recoils on its post.
 */
export const BEATS = Object.freeze({
  squash: Object.freeze({ sling: [0.84, 1.09], cannon: [0.78, 1.1] }), // [along the pull, across] at a full pull
  bobM: 0.008, // the seat's idle bob (sling), at bobHz
  bobHz: 0.8,
  whipOvershoot: 0.38, // the empty pouch flies past the fork by this share of the draw
  whipSettleS: 0.35, // and comes to rest in this time
  handoffM: 0.25, // the seat stays drawn until Boop's body leaves his standing place by this much (the push has begun)
  handoffMaxS: 0.4,
});

function smooth01(t) {
  const x = clamp(t, 0, 1);
  return x * x * (3 - 2 * x);
}

/** The pull's squash: [along the pull, across] at ``pull`` (1 at rest). */
export function pullSquash(launcher, pull) {
  const sq = BEATS.squash[launcher === "cannon" ? "cannon" : "sling"];
  const p = clamp(Number(pull) || 0, 0, 1);
  const e = p * p * (3 - 2 * p);
  return [1 + (sq[0] - 1) * e, 1 + (sq[1] - 1) * e];
}

/**
 * The empty pouch after the release, along the aim line from its rest point (m): it starts at the
 * draw (``-drawM``), flies past the fork by BEATS.whipOvershoot of the draw and settles in
 * BEATS.whipSettleS (an underdamped spring released from rest).
 */
export function whipAt(t, drawM) {
  const d = Math.max(0, Number(drawM) || 0);
  if (!(t > 0)) return -d;
  const r = BEATS.whipOvershoot;
  const lr = Math.log(r);
  const zeta = -lr / Math.sqrt(Math.PI * Math.PI + lr * lr);
  const zw = -Math.log(0.05) / BEATS.whipSettleS; // 5 percent left at the settle time
  const w = zw / zeta;
  const wd = w * Math.sqrt(1 - zeta * zeta);
  const e = Math.exp(-zw * t);
  return -d * e * (Math.cos(wd * t) + (zw / wd) * Math.sin(wd * t));
}

/** The cannon's recoil on its post after the shot (m back along the barrel). */
export function recoilAt(t) {
  if (!(t > 0)) return 0;
  if (t < CANNON.recoilOutS) return CANNON.recoilM * Math.sin((0.5 * Math.PI * t) / CANNON.recoilOutS);
  return CANNON.recoilM * (1 - smooth01((t - CANNON.recoilOutS) / CANNON.recoilBackS));
}

/**
 * The render transform of Boop's body (a column-major 4 x 4, as THREE.Matrix4.fromArray takes it):
 * turn by ``rot`` round his centre ``c`` (where the server's body is), move the centre to ``s``,
 * then squash by ``axial`` along the unit ``u`` and by ``lateral`` across it round the point ``p``
 * (x, y), and by ``lateral`` in depth round his centre. With rot 0, s = c and axial = lateral = 1 it
 * is the identity.
 */
export function bodyMatrix(c, s, rot, u, axial, lateral, p) {
  const cr = Math.cos(rot);
  const sr = Math.sin(rot);
  const ux = u[0];
  const uy = u[1];
  // A = axial u u^T + lateral n n^T (n = u turned by 90 deg), and lateral in z
  const a00 = axial * ux * ux + lateral * uy * uy;
  const a01 = (axial - lateral) * ux * uy;
  const a11 = axial * uy * uy + lateral * ux * ux;
  // L = A R
  const l00 = a00 * cr + a01 * sr;
  const l01 = -a00 * sr + a01 * cr;
  const l10 = a01 * cr + a11 * sr;
  const l11 = -a01 * sr + a11 * cr;
  const l22 = lateral;
  // t = p + A (s - p) - L c
  const dx = s[0] - p[0];
  const dy = s[1] - p[1];
  const tx = p[0] + a00 * dx + a01 * dy - (l00 * c[0] + l01 * c[1]);
  const ty = p[1] + a01 * dx + a11 * dy - (l10 * c[0] + l11 * c[1]);
  const tz = s[2] - l22 * c[2]; // in depth the squash is round his own centre
  return [l00, l10, 0, 0, l01, l11, 0, 0, 0, 0, l22, 0, tx, ty, tz, 1];
}

/** Apply a column-major 4 x 4 (bodyMatrix) to the point ``q`` = [x, y, z]. */
export function applyMatrix(m, q) {
  return [
    m[0] * q[0] + m[4] * q[1] + m[8] * q[2] + m[12],
    m[1] * q[0] + m[5] * q[1] + m[9] * q[2] + m[13],
    m[2] * q[0] + m[6] * q[1] + m[10] * q[2] + m[14],
  ];
}

/**
 * The drawn size of a column-major 4 x 4 (bodyMatrix, stretchMatrix): the cube root of its volume
 * scale. A turn or a stretch that keeps the volume gives 1. The Far Field's drawn size G gives G.
 * No matrix gives 1. The things on his body (the wings, the warmth, the stars) take this size.
 */
export function matrixSize(m) {
  if (!m) return 1;
  const det =
    m[0] * (m[5] * m[10] - m[6] * m[9]) - m[4] * (m[1] * m[10] - m[2] * m[9]) + m[8] * (m[1] * m[6] - m[2] * m[5]);
  const g = Math.cbrt(Math.abs(det));
  return Number.isFinite(g) && g > 1e-6 ? g : 1;
}

/**
 * The levels of the two steady sounds on the Range (AudioManager.airScale, .stretchScale): the
 * air and the stretch creak play only in flight, lower than in the room; in the launcher, at the
 * aim and once the run card is up (the tally), both are silent.
 */
export function rangeLoopLevels(on, phase) {
  if (!on) return { air: 1, stretch: 1 };
  if (phase !== "flight") return { air: 0, stretch: 0 };
  return { air: RANGE_SOUND.airScale, stretch: RANGE_SOUND.stretchScale };
}

/** The gate of Boop's contact sounds on the Range (AudioManager.contactGate). */
export class RangeContactGate {
  constructor() {
    this.phase = "off";
    this.n = 0;
    this.lastT = -1e9;
    this.flightT = -1e9;
  }

  /** The Range's phase (SCENE.range.phase) at time ``t`` (s). A new flight starts a new count. */
  setPhase(phase, t) {
    if (phase === this.phase) return;
    if (phase === "flight") {
      this.n = 0;
      this.lastT = -1e9;
      this.flightT = t;
    }
    this.phase = phase;
  }

  /** The dB change of a contact sound ({speed} m/s) at time ``t``, or false: silence. */
  admit(c, t) {
    if (this.phase !== "flight" || t - this.flightT < RANGE_SOUND.armS) return false;
    if (this.n >= RANGE_SOUND.maxPerRun || t - this.lastT < RANGE_SOUND.gapS) return false;
    const min = this.n === 0 ? RANGE_SOUND.firstMinSpeed : RANGE_SOUND.bounceMinSpeed;
    if (!(Number(c?.speed) >= min)) return false;
    const db = RANGE_SOUND.bounceDb[this.n];
    this.n += 1;
    this.lastT = t;
    return db;
  }
}

/** Starts of sounds in each whole second and the most in any 1 s window: [{t, kind}] -> report. */
export function startsPerSecond(log, t0 = 0, windowS = 1.0) {
  const ts = (log || []).map((e) => Number(e.t) - t0).filter((t) => t >= 0).sort((a, b) => a - b);
  const bins = [];
  for (const t of ts) {
    const k = Math.floor(t);
    while (bins.length <= k) bins.push(0);
    bins[k] += 1;
  }
  let most = 0;
  let j = 0;
  for (let i = 0; i < ts.length; i++) {
    while (ts[i] - ts[j] >= windowS) j++;
    most = Math.max(most, i - j + 1);
  }
  return { bins, most, total: ts.length };
}

/**
 * The chunks of a barrier break. ``mat``: the barrier's material; ``lenM``: its length; ``vel``:
 * Boop's velocity [x, y] at the break; ``hitT``: where along the barrier he went through (-0.5 at
 * one end, 0.5 at the other). Returns [{t, size: [x, y, z], v: [x, y, z], w: [x, y, z]}]: ``t``
 * along the barrier, the size in metres, the velocity (m/s) and the spin (rad/s).
 */
export function debrisChunks(mat, lenM, vel, hitT = 0, rnd = Math.random) {
  const L = Math.max(0.2, Number(lenM) || 1);
  const n = clamp(Math.round(16 + 1.2 * L), DEBRIS.min, DEBRIS.max);
  const shape = DEBRIS_SHAPE[mat] || DEBRIS_SHAPE.brick;
  const vx = Number(vel?.[0]) || 0;
  const vy = Number(vel?.[1]) || 0;
  const speed = Math.hypot(vx, vy);
  const ux = speed > 0.5 ? vx / speed : 1;
  const uy = speed > 0.5 ? vy / speed : 0;
  const base = Math.max(DEBRIS.minSpeed, speed);
  const h = clamp(Number(hitT) || 0, -0.5, 0.5);
  const near = Math.round(n * DEBRIS.nearHit);
  const out = [];
  for (let i = 0; i < n; i++) {
    const s = shape.size[0] + (shape.size[1] - shape.size[0]) * rnd();
    const carry = DEBRIS.carry[0] + (DEBRIS.carry[1] - DEBRIS.carry[0]) * rnd();
    const spread = (rnd() - 0.5) * 1.0; // radians about Boop's direction
    const c = Math.cos(spread);
    const sn = Math.sin(spread);
    const sp = base * carry;
    const t = i < near ? clamp(h + (rnd() - 0.5) * (0.5 / L), -0.5, 0.5) : (i - near + 0.5) / Math.max(1, n - near) - 0.5;
    out.push({
      t,
      size: [s * shape.dims[0], s * shape.dims[1], s * shape.dims[2]],
      v: [(ux * c - uy * sn) * sp, (ux * sn + uy * c) * sp + 0.8 + 2.2 * rnd(), (rnd() - 0.5) * 2.4],
      w: [(rnd() - 0.5) * 18, (rnd() - 0.5) * 18, (rnd() - 0.5) * 18],
    });
  }
  return out;
}

/** The camera's distance for a view of height ``h`` (m) with a vertical field of view (deg). */
export function cameraDistance(h, fovDeg) {
  return (0.5 * h) / Math.tan((0.5 * fovDeg * Math.PI) / 180);
}

/** The camera's far plane for a frame: past the farthest backdrop layer at any frame size. */
export function farFor(frameH, fovDeg, backM = 260) {
  return cameraDistance(frameH, fovDeg) + backM;
}

/**
 * The parallax layers behind the play plane (docs/RANGE.md section 8): each repeats every
 * ``period`` metres and is drawn only round the camera, so a stage of any width has its backdrop.
 * ``layerHalfWidth``: half the width (m) that a layer ``depth`` metres behind the play plane shows in
 * a frame; ``layerSlots``: the slots k (at x = k period) that cover it, one more on each side.
 */
export const LAYERS = Object.freeze({
  posts: Object.freeze({ z: 2.2, period: 5, pool: 96, pennantEvery: 5 }), // birch posts, a pennant each 25 m
  mid: Object.freeze({ z: 40, period: 35, pool: 18 }), // craft cut-outs
  clouds: Object.freeze({ z: 110, period: 60, pool: 14 }), // high paper clouds
  hills: Object.freeze({ z: 110, period: 200, width: 1200 }), // one strip that repeats every 200 m
  laneM: 2, // the lane's boards repeat every 2 m (two tones of 1 m)
});

export function layerHalfWidth(frameW, frameH, fovDeg, depth) {
  const D = cameraDistance(frameH, fovDeg);
  return (0.5 * frameW * (D + Math.max(0, depth))) / D;
}

export function layerSlots(cx, half, period) {
  const P = Math.max(1e-3, period);
  return [Math.floor((cx - half) / P) - 1, Math.ceil((cx + half) / P) + 1];
}

/** A stable value in [0, 1) for a slot (each slot keeps its own look when it comes back into view). */
export function slotHash(k, salt = 0) {
  let x = (Math.imul((k | 0) ^ 0x9e3779b9, 0x85ebca6b) ^ Math.imul(salt | 0, 0xc2b2ae35)) >>> 0;
  x = Math.imul(x ^ (x >>> 16), 0x7feb352d) >>> 0;
  x = Math.imul(x ^ (x >>> 15), 0x846ca68b) >>> 0;
  return ((x ^ (x >>> 16)) >>> 0) / 4294967296;
}

/**
 * The quiet sign of the next goal at the edge of the view (no number): null while the goal shows.
 * ``frame``: {cx, cy, w, h, topM}; ``goal``: {x, y} its world centre; ``fromX``: Boop's x.
 * Returns {side (1 right, -1 left), yFrac (0 at the bottom of the play space, 1 under the top band),
 * near (0 far, 1 close: the ring of the sign fills as he comes near)}.
 */
export const GOAL_SIGN = Object.freeze({ nearM: 4, farM: 320, edgeFrac: 0.08 });
export function goalSign(frame, goal, fromX) {
  if (!frame || !goal || !Number.isFinite(goal.x)) return null;
  const left = frame.cx - 0.5 * frame.w;
  const right = frame.cx + 0.5 * frame.w;
  if (goal.x >= left && goal.x <= right) return null;
  const yBot = frame.cy - 0.5 * frame.h;
  const yTop = frame.cy + 0.5 * frame.h - (Number(frame.topM) || 0);
  const e = GOAL_SIGN.edgeFrac;
  const yFrac = clamp((goal.y - yBot) / Math.max(1e-6, yTop - yBot), e, 1 - e);
  const d = Math.max(GOAL_SIGN.nearM, Math.abs(goal.x - fromX));
  const near = clamp(1 - Math.log(d / GOAL_SIGN.nearM) / Math.log(GOAL_SIGN.farM / GOAL_SIGN.nearM), 0, 1);
  return { side: goal.x > right ? 1 : -1, yFrac, near };
}

/**
 * The stage intro at ``t`` seconds from its start: {phase: "still" | "fade" | "done", fade: 0..1}.
 * "still": the overview; "fade": the cross-fade from the overview's picture to the launcher view
 * (fade is the overview picture's opacity going from 1 to 0); "done": the launcher view.
 */
export function introAt(t, skipped = false) {
  if (skipped || t >= INTRO.stillS + INTRO.fadeS) return { phase: "done", fade: 0 };
  if (t < INTRO.stillS) return { phase: "still", fade: 1 };
  return { phase: "fade", fade: 1 - (t - INTRO.stillS) / INTRO.fadeS };
}

/**
 * The aim from a drag: Boop flies along the line of the drag, always forward (to the right).
 * - A drag back (to the left) shoots against it, as a sling: pull back and down to lob up.
 * - A drag forward shoots along it: point where he should go.
 * - A drag within ``AIM.upWithinDeg`` of the vertical (a pull straight down or a point straight
 *   up) shoots up.
 * ``dx``, ``dy``: the drag (y up), and ``fullM``: the drag of a full pull, in one unit (the page
 * uses CSS px: dragFullPx). Returns {pull, angleDeg, ok, back}: ``ok`` when the pull reaches
 * ``pullMin`` (a shorter one cancels on release); ``back`` when the drag went back (the pouch is
 * under the pointer).
 */
/**
 * The drag of a full pull in CSS px on a page ``pageW`` x ``pageH``: AIM.fullDragFrac of the page's
 * 16:9 height (its height, or 9/16 of its width when that is less), or the launcher's stroke on the
 * screen ``strokePx`` when that is longer. Page pixels: the same drag at every zoom.
 */
export function dragFullPx(pageW, pageH, strokePx = 0) {
  const W = Number(pageW) || 0;
  const H = Number(pageH) || 0;
  return Math.max(Number(strokePx) || 0, AIM.fullDragFrac * Math.min(H, (9 / 16) * W));
}

export function aimFromDrag(dx, dy, fullM, angleRange = [-30, 85], pullMin = 0.08) {
  const len = Math.hypot(dx, dy);
  const pull = clamp(len / Math.max(1e-6, fullM), 0, 1);
  if (!(len > 1e-6)) return { pull, angleDeg: clamp(30, angleRange[0], angleRange[1]), ok: false, back: false };
  const back = dx < 0;
  let ang = (Math.atan2(back ? -dy : dy, Math.abs(dx)) * 180) / Math.PI; // -90 .. 90: the drag's line, forward
  if (ang < -(90 - AIM.upWithinDeg)) ang = -ang; // near the vertical: up
  ang = clamp(ang, angleRange[0], angleRange[1]) + 0; // + 0: no -0
  return { pull, angleDeg: ang, ok: pull >= pullMin, back };
}

/**
 * The true first metres of a launch (world x, y points from Boop's seat), for the aim's dots.
 * The launcher's plate (the pouch, the piston) runs its stroke ``strokeM`` along the aim like a
 * released spring to the speed ``speed`` (server/range_world.py ``_piston_step``); across the aim
 * line gravity acts freely (a slow push lets him sag), then he flies a ballistic arc. The points
 * are ``AIM.dotM`` apart along the path from ``AIM.startM`` (off Boop's body), up to ``AIM.arcM``
 * from the seat or to ``floorY`` (his centre ``AIM.floorM`` over the floor).
 * Measured on the stand-in (docs/worklog/opus-range.md section 18): within 2.2 deg and 0.06 m of the
 * real path at a pull of 0.6 or more, within 6.3 deg and 0.17 m at 0.3.
 */
export function aimArc(seat, angleDeg, speed, strokeM, floorY = -Infinity, opts = {}) {
  const arcM = opts.arcM ?? AIM.arcM;
  const dotM = opts.dotM ?? AIM.dotM;
  const startM = opts.startM ?? AIM.startM;
  const g = AIM.g;
  const a = (angleDeg * Math.PI) / 180;
  const ux = Math.cos(a);
  const uy = Math.sin(a);
  const nx = -uy;
  const ny = ux;
  const gn = -g * ny; // gravity across the aim line
  const v = Math.max(0.05, Number(speed) || 0);
  const L = Math.max(0.02, Number(strokeM) || 0.3);
  const w = v / L;
  const tr = (0.5 * Math.PI) / w; // the push's time
  const at = (t) => {
    if (t <= tr) {
      const s = L * (1 - Math.cos(w * t));
      const c = 0.5 * gn * t * t;
      return [seat[0] + ux * s + nx * c, seat[1] + uy * s + ny * c];
    }
    const p = at(tr);
    const vx = v * ux + nx * gn * tr;
    const vy = v * uy + ny * gn * tr;
    const q = t - tr;
    return [p[0] + vx * q, p[1] + vy * q - 0.5 * g * q * q];
  };
  const out = [];
  let prev = [seat[0], seat[1]];
  let run = 0;
  let next = Math.max(dotM, startM);
  const dt = Math.min(0.004, 0.02 / v);
  for (let t = dt; t < 3; t += dt) {
    const p = at(t);
    if (p[1] < floorY) break;
    run += Math.hypot(p[0] - prev[0], p[1] - prev[1]);
    prev = p;
    if (run >= next) {
      out.push(p);
      next += dotM;
    }
    if (run >= arcM || Math.hypot(p[0] - seat[0], p[1] - seat[1]) >= arcM) break;
  }
  // A shot that meets the floor before the first dot (the cannon aimed down) still shows one dot,
  // where he meets it
  if (!out.length && run >= 0.5 * startM) out.push(prev);
  return out;
}

/**
 * The aim's arrow (AIM_ARROW): {pts (the shaft's centre line, from its start to the head's base),
 * tip, dir (the unit direction at the tip), lengthM, headLen}. The shape follows aimArc (the true
 * path from the seat), so its first direction is the true launch direction; its length along the
 * path grows with ``pull`` (0 to 1). Where the floor ends the path before 0.6 of that length (a
 * shot aimed down), the arrow runs straight along the aim instead, at its full length.
 * ``scale``: the view's width over the play view's (1 or more). Each size grows with it, so the
 * arrow keeps its size on the page in a wider view (and shows more of the true path).
 */
export function aimArrow(seat, angleDeg, pull, speed, strokeM, floorY = -Infinity, scale = 1) {
  const A = AIM_ARROW;
  const s = Math.max(1, Number(scale) || 1);
  const p = clamp(Number(pull) || 0, 0, 1);
  const want = s * (A.minM + (A.maxM - A.minM) * p);
  const startM = s * A.startM;
  const stepM = s * A.stepM;
  let pts = aimArc(seat, angleDeg, speed, strokeM, floorY, { arcM: startM + want, dotM: stepM, startM }).slice(0, A.maxPts);
  const along = (q) => {
    let L = 0;
    for (let i = 1; i < q.length; i++) L += Math.hypot(q[i][0] - q[i - 1][0], q[i][1] - q[i - 1][1]);
    return L;
  };
  if (pts.length < 2 || along(pts) < 0.6 * want) {
    // The floor ends the path at once (aimed down): a straight arrow along the aim, at its full length
    const a = (angleDeg * Math.PI) / 180;
    const u = [Math.cos(a), Math.sin(a)];
    const n = Math.max(2, Math.min(A.maxPts, Math.ceil(want / stepM) + 1));
    pts = Array.from({ length: n }, (_, i) => {
      const d = startM + (want * i) / (n - 1);
      return [seat[0] + u[0] * d, seat[1] + u[1] * d];
    });
  }
  const lengthM = along(pts);
  const tip = pts[pts.length - 1];
  const q = pts[pts.length - 2];
  const dl = Math.hypot(tip[0] - q[0], tip[1] - q[1]) || 1;
  const dir = [(tip[0] - q[0]) / dl, (tip[1] - q[1]) / dl];
  // The shaft ends at the head's base: the points within the head's length of the tip go
  const headLen = Math.min(s * A.headLen, 0.5 * lengthM);
  let run = 0;
  let k = pts.length - 1;
  while (k > 0 && run < headLen) {
    run += Math.hypot(pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1]);
    k--;
  }
  const shaft = pts.slice(0, Math.max(1, k + 1));
  shaft.push([tip[0] - dir[0] * headLen, tip[1] - dir[1] * headLen]);
  return { pts: shaft, tip, dir, lengthM, headLen, scale: s };
}

/**
 * The arrow's flat shape: a ribbon round the shaft's centre line and a triangle head (their widths
 * grow with the arrow's ``scale``), grown by ``grow`` m all round (the rim). Returns
 * {xy: [x0, y0, x1, y1, ...], tris: [i, j, k, ...]}.
 */
export function arrowShape(arrow, grow = 0) {
  const A = AIM_ARROW;
  const P = arrow.pts;
  const s = Math.max(1, Number(arrow.scale) || 1);
  const hw = 0.5 * A.shaftW * s + grow;
  const xy = [];
  const tris = [];
  const n = P.length;
  for (let i = 0; i < n; i++) {
    const a = P[Math.max(0, i - 1)];
    const b = P[Math.min(n - 1, i + 1)];
    let tx = b[0] - a[0];
    let ty = b[1] - a[1];
    const tl = Math.hypot(tx, ty) || 1;
    tx /= tl;
    ty /= tl;
    let px = P[i][0];
    let py = P[i][1];
    if (i === 0) {
      px -= tx * grow; // the rim goes round the shaft's start too
      py -= ty * grow;
    }
    xy.push(px - ty * hw, py + tx * hw, px + ty * hw, py - tx * hw);
    if (i > 0) {
      const j = 2 * (i - 1);
      tris.push(j, j + 1, j + 2, j + 1, j + 3, j + 2);
    }
  }
  const d = arrow.dir;
  const base = P[n - 1];
  const hh = 0.5 * A.headW * s + 1.6 * grow;
  const back = grow;
  const bx = base[0] - d[0] * back;
  const by = base[1] - d[1] * back;
  const v = xy.length / 2;
  xy.push(bx - d[1] * hh, by + d[0] * hh, bx + d[1] * hh, by - d[0] * hh, arrow.tip[0] + d[0] * 2 * grow, arrow.tip[1] + d[1] * 2 * grow);
  tris.push(v, v + 1, v + 2);
  return { xy, tris };
}

/** The warmth of a part at ``share`` of its limit: 0 below WARM.from, 1 at the limit. */
export function warmth(share) {
  return clamp((Number(share) - WARM.from) / (1 - WARM.from), 0, 1);
}

/** Gear sparks from WARM.sparkFrom of the limit on a part that wears gear. */
export function sparks(share, hasGear) {
  return Boolean(hasGear) && Number(share) >= WARM.sparkFrom;
}

/** The ghost of the last pull: "soft" (grey) for a weak run, "hurt" (red) for a knock-out or a pop, "clear". */
export function ghostKind(result) {
  if (result === "ko" || result === "pop") return "hurt";
  if (result === "clear") return "clear";
  return "soft";
}

// The gear's words for the shop's buy line: [none owned yet, a tier owned and a better one for sale]
const GEAR_WORDS = Object.freeze({
  helmet: ["a helmet", "a better helmet"],
  chestpad: ["a chest pad", "a better chest pad"],
  kneepads: ["kneepads", "better kneepads"],
});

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

function goalWord(key) {
  return GOAL_WORDS[key] || "the barrier";
}

// The goals with a plural name: "the bricks took 78% of the force they need"
const GOAL_PLURAL = Object.freeze(new Set(["bricks"]));

/**
 * One plain line for the run card: what happened, as a fact. The card is an info panel: it gives
 * no advice (the owner, 2026-12-09: "just have it be a info panel the player can determine how to
 * proceed with the info"). ``run``: SCENE.range.last_run. A knock-out or a lost limb: what and
 * where ("Knocked out on the bricks.": hurt_readout.js hurtHeadline). A miss: where he went or how
 * much of the force the goal took. The other arguments are kept for the callers; the line does not
 * read them (the shop row names the gear).
 */
// eslint-disable-next-line no-unused-vars
export function causeLine(run, kit = null, worn = null, isCourse = false, freeKit = false) {
  if (!run) return "";
  const why = String(run.why || "");
  if (run.result === "clear") {
    const goals = run.goals || [];
    const barrier = goals.some((g) => g.kind === "barrier");
    const target = goals.find((g) => g.kind === "target");
    if (!barrier && target) return `Cleared! Boop rang ${GOAL_WORDS[target.key] || "the bell"} and stayed whole.`;
    return "Cleared! Boop broke through and stayed whole.";
  }
  if (run.result === "ko" || run.result === "pop") return hurtHeadline(run);
  const goals = run.goals || [];
  const next = goals.find((g) => !g.met) || goals[goals.length - 1];
  const key = run.piece || next?.key;
  const name = goalWord(key);
  // He passed the goal and did not touch it: over it or under it (last_run.passed, from the height
  // of his centre where he passed its far side)
  if (why === "over") {
    if (run.passed === "under") return `Under: Boop flew under ${name}.`;
    return run.passed === "over" ? `Over: Boop flew over ${name}.` : `Missed: Boop flew past ${name}.`;
  }
  // He came to the goal over its top and bounced back (stage 1: the wall over the door)
  if (why === "short" && run.passed === "high") return `Too high: Boop hit above ${name}.`;
  if (why === "short" || !next || !(next.hits > 0)) return `Short: Boop did not reach ${name}.`;
  const pct = Math.round(100 * clamp(Number(next.force_n) / Math.max(1, Number(next.need_n)), 0, 0.99));
  return `Too soft: ${name} took ${pct}% of the force ${GOAL_PLURAL.has(key) ? "they need" : "it needs"}.`;
}

// The parts that each piece of gear covers, in plain words (server/range_progress.py KIT "parts")
const GEAR_PARTS = Object.freeze({ helmet: ["His head", "gets"], chestpad: ["His chest and hips", "get"], kneepads: ["His legs", "get"] });

/**
 * A buy's one plain line: what the player gets, from the data (``now_v`` and ``next_v`` of
 * SCENE.range.wallet.next). Gear: "His head gets 60% tougher." (the part's limit grows by that
 * much from now). A launcher: "Launches him 22% faster." (its top speed from now). A launcher that
 * is of no use yet (``use`` false, server/range_progress.py launcher_use): the launch that leaves
 * him whole is no faster with it, so the line names the gear to wear first (``held``).
 */
export function buyLine(o) {
  const now = Number(o?.now_v);
  const next = Number(o?.next_v);
  if (o?.kind === "gear") {
    const [who, verb] = GEAR_PARTS[o.key] || ["He", "gets"];
    const base = Number.isFinite(now) && now > 0 ? Math.max(1, now) : 1;
    const pct = Math.round(100 * (next / base - 1));
    return `${who} ${verb} ${pct}% tougher.`;
  }
  if (o?.use === false) {
    const gear = GEAR_WORDS[o.held];
    return gear ? `No faster launch yet: wear ${gear[1]} first.` : "No faster launch yet: his body is the limit.";
  }
  if (!(now > 0)) return `A new launcher: ${Math.round(next)} m/s at a full pull.`;
  return `Launches him ${Math.round(100 * (next / now - 1))}% faster.`;
}

/**
 * The side log's word for a run's pay (server/range_progress.py PayLine): "first clear", "clear",
 * or, for a run that did not clear, the share of the goal's force that Boop gave ("64% force",
 * the number of the card's "took 64%").
 */
export function payWord(line) {
  const kind = line?.kind;
  if (kind === "first") return "first clear";
  if (kind === "clear") return "clear";
  // A course with no goal pays for what the flight measured (the Open Field)
  if (kind === "distance") return `${Math.round(Number(line?.value) || 0)} m`;
  if (kind === "air") return `${Math.round(Number(line?.value) || 0)} s in the air`;
  // A new medal of a goal ladder (server/range_goals.py): its name
  if (kind === "medal") return String(line?.text || "medal").toLowerCase();
  // The pay of a run with picks (server/range_run.py pay_lines): "run: 3 of 6"
  if (kind === "run") return String(line?.text || "run");
  // A wrecking course (server/wreck.py): the share of the yard that he wrecked
  if (kind === "wreck") return `${Math.round(100 * Math.min(1, Number(line?.value) || 0))}% wrecked`;
  if (kind === "chain" || kind === "combo") return kind;
  const share = Number(line?.value);
  return share > 0 ? `${Math.round(100 * Math.min(1, share))}% force` : "force";
}

/**
 * The keys that the card's two buttons show. Space is the primary button's key, except when the
 * player looked away after the run: then Space brings the view back to Boop ("Back to Boop" shows
 * it, as before the launch), and each card button shows its own key (Again R, Next Enter).
 * On the page, one key has one meaning at a time.
 */
export function cardKeys(primary, lookAway = false) {
  const space = !lookAway;
  return {
    again: space && primary === "again" ? "Space" : "R",
    next: space && primary === "next" ? "Space" : "Enter",
  };
}

/**
 * After a page load with a save, the Range opens at the newest open stage, not at stage 1.
 * Returns the stage index to open, or -1 to stay (a long course, or already there).
 */
export function resumeLevel(levelsOpen, level, course = "") {
  const target = Math.max(0, Math.floor(Number(levelsOpen) || 1) - 1);
  return !course && target > 0 && level !== target ? target : -1;
}

/** Money from cents, as the card and the Shop show it: the bar's form (range_money.js formatMoney). */
export function dollars(cents) {
  return formatMoney(cents);
}

/**
 * The run card's content.
 * - run: SCENE.range.last_run; eco: SCENE.range.wallet; last: SCENE.range.wallet.last (the
 *   pay lines of the run); moneyCents: the wallet; levelIdx and levelsOpen from SCENE.range.
 * Returns {tone, line, payCents, buys: [{key, label, price, ok}], next: bool, primary}.
 */
export function cardModel({ run, eco, last, moneyCents, levelIdx, levelsOpen, levelCount, materialsOpen = false, worn = null, isCourse = false, freeKit = false }) {
  const tone = run?.result || "weak";
  const lastStage = levelCount > 0 && levelIdx === levelCount - 1;
  const line = tone === "clear" && lastStage ? "All six stages cleared! Boop broke through and stayed whole." : causeLine(run, eco?.kit, worn, isCourse, freeKit);
  const payCents = Number(last?.total_cents ?? 0) || 0;
  const offers = Array.isArray(eco?.next) ? eco.next.slice(0, 2) : [];
  const buys = offers.map((o) => ({
    key: o.key,
    label: `${o.name}${o.tier ? `: ${o.tier}` : ""}`,
    detail: buyLine(o),
    price: Number(o.price) || 0,
    ok: (Number(moneyCents) || 0) >= Math.round((Number(o.price) || 0) * 100),
  }));
  const cleared = tone === "clear";
  // A long course has no next stage (the stage list goes back)
  const next = !isCourse && levelIdx + 1 < levelCount && (levelIdx + 1 < levelsOpen || cleared);
  return { tone, line, payCents, buys, next, primary: cleared && next ? "next" : "again" };
}

/**
 * The mean position of each part's surface vertices. ``pos``: Float32Array of xyz; ``surfPart``:
 * the part index of each surface vertex (HELLO.range.parts.surf_part); ``out``: Float64Array(n*3).
 * Returns the count of vertices of each part.
 */
export function partCentroids(pos, surfPart, nParts, out, counts = new Int32Array(nParts)) {
  out.fill(0);
  counts.fill(0);
  const n = Math.min(surfPart.length, Math.floor(pos.length / 3));
  for (let i = 0; i < n; i++) {
    const p = surfPart[i];
    if (p >= nParts) continue;
    out[3 * p] += pos[3 * i];
    out[3 * p + 1] += pos[3 * i + 1];
    out[3 * p + 2] += pos[3 * i + 2];
    counts[p] += 1;
  }
  for (let p = 0; p < nParts; p++) {
    const c = counts[p] || 1;
    out[3 * p] /= c;
    out[3 * p + 1] /= c;
    out[3 * p + 2] /= c;
  }
  return counts;
}

/** HELLO.range.parts.surf_part ("0012...") as a Uint8Array. */
export function parseSurfPart(text) {
  const s = String(text || "");
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i) - 48;
  return out;
}

/**
 * The side of the run card ("left" or "right"): the side that covers the fewest of Boop's points
 * (his body, the place of his last hit), then the fewest points of the stage's goal (the goal of the
 * stage that the card reports on: ship-3, 2026-12-09, the Rampart's card covered the glass). Boop
 * weighs more: the card never covers him. ``W``: the page's width, ``cw``: the card's width,
 * ``boop``, ``goal``: screen points {x}. A tie keeps the right.
 */
export function cardSide(W, cw, boop = [], goal = []) {
  const under = (x0, p) => p && Number.isFinite(p.x) && p.x > x0 - 60 && p.x < x0 + cw + 60;
  const cost = (x0) => 1000 * boop.filter((p) => under(x0, p)).length + goal.filter((p) => under(x0, p)).length;
  return cost(16) < cost(W - 16 - cw) ? "left" : "right";
}
