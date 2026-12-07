/**
 * The Range's page logic with no three.js and no DOM (docs/RANGE.md section 8), so node tests
 * can run it (tests/e2e/test_range_logic.mjs).
 *
 * - Frames: the still overview of a whole rig, and the still launcher view (6.8 m wide at 16:9,
 *   so that Boop stands about 74 px tall at 720p). A solid band at the top of the screen holds the
 *   page's controls: the frames keep the rig and Boop under it (``topFrac``).
 * - The flight camera: it follows Boop in x and y with a critically damped spring. It never
 *   shakes, rolls, zooms or pans on its own: the view keeps its size, only its centre moves.
 * - The stage intro: a still frame of the whole rig for 1.0 s, then a 0.25 s cross-fade to the
 *   still launcher view. A click or a key skips it.
 * - The aim: a drag on the launcher sets the pull (0 to 1) and the angle.
 * - The run card: one line, the pay, up to two buys, and Again or Next.
 * - The warmth of a part (50 to 100 percent of its limit) and the sparks of gear (75 percent on).
 */

export const INTRO = Object.freeze({ stillS: 1.0, fadeS: 0.25 });
export const FOLLOW = Object.freeze({
  omega: 5.0, // rad/s: the critically damped follow of the flight camera
  leadTauS: 0.15, // s: the smoothing of Boop's speed for the lead (the target leads him by 2 v / omega)
  aimFracX: 0.4, // Boop sits at this part of the view width from the left when the camera follows
  topFrac: 0.68, // the camera rises when Boop goes above this part of the height under the top band
  floorMarginM: 0.35, // the floor sits this far above the bottom of the view
  keepM: 0.8, // Boop stays at least this far inside the right edge, also past the rig
  frontS: 0.07, // s: on a fast shot the hard limit keeps this many seconds of his flight in front of him
  frontMaxFrac: 0.4, // and at most this part of the view width
  keepTopM: 0.75, // and this far under the top band
  insideM: 0.4, // a hard limit after the damped step: Boop's centre never comes nearer an edge
  insideTopM: 0.35, // the hard limit under the top band: his half height and a little
  restDeadM: 0.06, // in the tally the target holds still until Boop moves this far: no chase of a rock
});
export const AIM = Object.freeze({
  dragFullFrac: 0.22, // a drag of this part of the view width is a full pull
  grabRadiusM: 0.9, // a press within this distance of the launcher grabs it
});
export const LAUNCHER_FRAC = 0.2; // the launcher sits at this part of the view width from the left
// The Spring Cannon behind the launcher's x = 0: Boop stands at -0.35 m, the breech is 0.66 m behind
// him and its rim 0.27 m round, with a margin: the launcher view keeps this much on its left.
export const LAUNCHER_BACK_M = 1.35;
export const WARM = Object.freeze({ from: 0.5, sparkFrom: 0.75 });
export const GHOST = Object.freeze({ lengthM: 1.5 });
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
  return { x0: rigX + x0, x1: rigX + x1, y0: rigY, y1: rigY + y1 };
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
 *   from the left edge: the cannon's breech shows), the floor FOLLOW.floorMarginM above the
 *   bottom; a high ledge lifts the view so the launcher shows under the band.
 */
export function stageFrames(level, rigX, rigY, viewM, aspect, topFrac = 0) {
  const a = aspect > 0.2 ? aspect : 16 / 9;
  const tf = clamp(Number(topFrac) || 0, 0, 0.4);
  const box = rigBox(level, rigX, rigY);
  const bw = box.x1 - box.x0 + 1.0;
  const bh = box.y1 - box.y0 + 0.9;
  const ow = Math.max(bw, (bh * a) / (1 - tf));
  const overview = view(0.5 * (box.x0 + box.x1), box.y0 - 0.35 + 0.5 * (ow / a), ow, a, tf);
  const vw = Number(viewM?.[0]) || 6.8;
  const vh = vw / a;
  const topM = tf * vh;
  const lx = rigX + Number(level?.launch?.[0] ?? 0);
  const ly = rigY + Number(level?.launch?.[1] ?? 0);
  let cy = rigY - FOLLOW.floorMarginM + 0.5 * vh;
  if (ly + 1.2 > cy + 0.5 * vh - topM) cy = ly + 1.2 + topM - 0.5 * vh;
  const back = Math.max(LAUNCHER_FRAC * vw, LAUNCHER_BACK_M);
  const launcher = view(lx - back + 0.5 * vw, cy, vw, a, tf);
  return { overview, launcher, box };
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
 * Where the flight camera's centre wants to be: Boop at FOLLOW.aimFracX across, the floor at the
 * bottom until Boop climbs above FOLLOW.topFrac of the height, then the view rises with him. The
 * centre stays between the launcher view (``home``) and the rig's right end, and between the
 * floor and the rig's top, but Boop comes first: a launch over the rig's top or past its end
 * keeps him FOLLOW.keepM inside the right edge and FOLLOW.keepTopM under the top edge.
 */
export function followTarget(com, home, box) {
  const w = home.w;
  const h = home.h;
  const topM = Number(home.topM) || 0;
  let cx = com[0] + (0.5 - FOLLOW.aimFracX) * w;
  const floorCy = box.y0 - FOLLOW.floorMarginM + 0.5 * h;
  const top = floorCy - 0.5 * h + FOLLOW.topFrac * (h - topM);
  let cy = com[1] > top ? floorCy + (com[1] - top) : floorCy;
  cx = clamp(cx, home.cx, Math.max(home.cx, box.x1 + 0.5 - 0.5 * w));
  cy = clamp(cy, floorCy, Math.max(floorCy, box.y1 + 0.6 + topM - 0.5 * h));
  cx = Math.max(cx, com[0] - 0.5 * w + FOLLOW.keepM);
  cy = Math.max(cy, com[1] - 0.5 * h + topM + FOLLOW.keepTopM);
  return [cx, cy];
}

/**
 * The tally's dead zone: the held target moves only when the new target leaves a box of
 * ``deadM`` round it, and then only to the box's edge. A resting Boop rocks by millimetres; the
 * camera stays still for that and moves for a real roll.
 */
export function restHold(held, tx, ty, deadM = FOLLOW.restDeadM) {
  if (!held) return [tx, ty];
  return [clamp(held[0], tx - deadM, tx + deadM), clamp(held[1], ty - deadM, ty + deadM)];
}

/** The flight camera: a still frame that follows a target with a critically damped spring. */
export class FollowCamera {
  constructor() {
    this.cx = 0;
    this.cy = 0;
    this.vx = 0;
    this.vy = 0;
    this.w = 6.8;
    this.h = 3.825;
    this.topM = 0;
  }

  /** A cut to a still frame (a new stage, Again, the overview). */
  cut(frame) {
    this.cx = frame.cx;
    this.cy = frame.cy;
    this.w = frame.w;
    this.h = frame.h;
    this.topM = Number(frame.topM) || 0;
    this.vx = 0;
    this.vy = 0;
  }

  /** Follow a target centre; the size never changes. */
  follow(tx, ty, dt, omega = FOLLOW.omega) {
    [this.cx, this.vx] = stepDamped(this.cx, this.vx, tx, omega, dt);
    [this.cy, this.vy] = stepDamped(this.cy, this.vy, ty, omega, dt);
  }

  /**
   * After the damped step: move the centre just enough that the point (Boop's centre) is ``m``
   * inside each edge (``mTop`` under the top band at the top). The damped follow lags a very fast
   * launch or fall; this keeps Boop on the screen. On a fast shot (``vx``, m/s) the edge in front
   * of him keeps FOLLOW.frontS of his flight free, so that he never runs at the edge. When the
   * limit holds, the follow takes his speed, so that it goes on smoothly from there. It moves with
   * Boop, in his direction, so it adds no shake. It never takes the centre below ``minCy`` (the
   * floor frame: Boop on the floor shows there, also when he lands flat).
   */
  keepInside(px, py, minCy = -Infinity, vx = 0, m = FOLLOW.insideM, mTop = this.topM + FOLLOW.insideTopM) {
    const front = (v) => clamp(m + FOLLOW.frontS * Math.max(0, v), m, Math.max(m, FOLLOW.frontMaxFrac * this.w));
    const hr = 0.5 * this.w - front(vx);
    const hl = 0.5 * this.w - front(-vx);
    const hy = 0.5 * this.h - m;
    const ht = 0.5 * this.h - mTop;
    if (px > this.cx + hr) {
      this.cx = px - hr;
      this.vx = Math.max(this.vx, vx);
    } else if (px < this.cx - hl) {
      this.cx = px + hl;
      this.vx = Math.min(this.vx, vx);
    }
    if (py > this.cy + ht) this.cy = py - ht;
    else if (py < this.cy - hy) this.cy = Math.max(py + hy, Math.min(this.cy, minCy));
  }

  get frame() {
    return { cx: this.cx, cy: this.cy, w: this.w, h: this.h, topM: this.topM };
  }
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
 * The Spring Cannon's barrel round its pivot at Boop's centre (client/src/range_view.js): the
 * breech 0.66 m behind, the rim 0.18 m in front, 0.31 m round with its rings. Aimed up, the
 * breech goes down. ``cannonLift`` lifts the cannon on its post (and Boop in it, a render-only
 * shift that ends LIFT_OUT_S into the flight) so that no part of it goes under the floor.
 */
export const CANNON = Object.freeze({ pivotY: 0.2, backM: 0.66, frontM: 0.18, radiusM: 0.31, marginM: 0.03, liftOutS: 0.12 });

/** The lowest point of the barrel under its pivot (m, negative: below the pivot) at an aim. */
export function cannonLowest(angleDeg) {
  const a = (Number(angleDeg) * Math.PI) / 180;
  const s = Math.sin(a);
  return Math.min(-CANNON.backM * s, CANNON.frontM * s) - CANNON.radiusM * Math.abs(Math.cos(a));
}

/** How far the cannon's pivot goes up at an aim so that the barrel stays over the floor (m). */
export function cannonLift(angleDeg) {
  return Math.max(0, CANNON.marginM - (CANNON.pivotY + cannonLowest(angleDeg)));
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
 * The aim from a drag on the launcher: the launch goes against the drag (pull back to shoot).
 * ``dx``, ``dy``: the drag in metres at Boop's plane (y up). Returns {pull, angleDeg, ok}.
 * ``ok``: the pull reaches ``pullMin`` (a shorter one cancels on release).
 */
export function aimFromDrag(dx, dy, fullM, angleRange = [-30, 85], pullMin = 0.08) {
  const len = Math.hypot(dx, dy);
  const pull = clamp(len / Math.max(1e-6, fullM), 0, 1);
  let ang = len > 1e-6 ? (Math.atan2(-dy, -dx) * 180) / Math.PI : 30;
  ang = clamp(ang, angleRange[0], angleRange[1]);
  return { pull, angleDeg: ang, ok: pull >= pullMin };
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

const PART_WORDS = Object.freeze({
  head: "head",
  torso: "chest",
  pelvis: "hips",
  arm_l: "left arm",
  arm_r: "right arm",
  leg_l: "left leg",
  leg_r: "right leg",
});

// The gear that covers each part (server/range_levels.py PART_GEAR); the arms have none yet
const PART_GEAR = Object.freeze({ head: "helmet", torso: "chestpad", pelvis: "chestpad", leg_l: "kneepads", leg_r: "kneepads" });
// The advice: [none owned yet, a tier owned and a better one for sale]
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
});

function goalWord(key) {
  return GOAL_WORDS[key] || "the barrier";
}

/**
 * One plain line for the run card: the result, or the cause of the failure.
 * ``run``: SCENE.range.last_run. ``kit``: SCENE.range.wallet.kit (the gear that the player owns:
 * the advice names a better tier, or only "Pull less." at the top).
 */
export function causeLine(run, kit = null) {
  if (!run) return "";
  const part = PART_WORDS[run.part] || run.part || "";
  const why = String(run.why || "");
  if (run.result === "clear") {
    const goals = run.goals || [];
    const barrier = goals.some((g) => g.kind === "barrier");
    if (!barrier && goals.some((g) => g.kind === "target")) return "Cleared! Boop rang the bell and stayed whole.";
    return "Cleared! Boop broke through and stayed whole.";
  }
  if (run.result === "ko" || run.result === "pop") {
    // Too hard: say it plainly, say what took it, and say what to do (pull less, or the gear).
    // The sling's pouch holds his chest: its over-pull snaps the chest.
    const sling = why.endsWith("_launch") && !why.startsWith("tear") && run.launcher === "sling";
    const took = why.startsWith("tear") ? "stretched too far" : why.endsWith("_launch") ? "took the launcher's push" : "took the hit";
    const end = run.result === "ko" ? "and knocked him out" : sling ? "and it popped off" : "and popped off";
    const key = PART_GEAR[run.part];
    const row = key && Array.isArray(kit) ? kit.find((k) => k?.key === key) : null;
    const level = Number(row?.level) || 0;
    const more = !row || !(Number(row.level) >= Number(row.top));
    const fix = key && more ? `Pull less, or wear ${GEAR_WORDS[key][level > 0 ? 1 : 0]}.` : "Pull less.";
    return sling ? `Too hard: the sling snapped his ${part} ${end}. ${fix}` : `Too hard: his ${part} ${took} ${end}. ${fix}`;
  }
  const goals = run.goals || [];
  const next = goals.find((g) => !g.met) || goals[goals.length - 1];
  const name = goalWord(run.piece || next?.key);
  if (why === "over") return `Over: Boop flew past ${name}.`;
  if (why === "short" || !next || !(next.hits > 0)) return `Short: Boop did not reach ${name}.`;
  const pct = Math.round(100 * clamp(Number(next.force_n) / Math.max(1, Number(next.need_n)), 0, 0.99));
  return `Too soft: ${name} took ${pct}% of what it needs.`;
}

/** Money in whole dollars from cents, as the card shows it. */
export function dollars(cents) {
  const v = Math.round(Number(cents) || 0) / 100;
  return `$${Number.isInteger(v) ? v : v.toFixed(2)}`;
}

/**
 * The run card's content.
 * - run: SCENE.range.last_run; eco: SCENE.range.wallet; last: SCENE.range.wallet.last (the
 *   pay lines of the run); moneyCents: the wallet; levelIdx and levelsOpen from SCENE.range.
 * Returns {tone, line, payCents, buys: [{key, label, price, ok}], next: bool, primary}.
 */
export function cardModel({ run, eco, last, moneyCents, levelIdx, levelsOpen, levelCount, materialsOpen = false }) {
  const tone = run?.result || "weak";
  const lastStage = levelCount > 0 && levelIdx === levelCount - 1;
  let line = tone === "clear" && lastStage ? "All six stages cleared! Boop broke through and stayed whole." : causeLine(run, eco?.kit);
  // No kit answers a tear (Jelly tears its arms on the Big Wall): the material does
  if (materialsOpen && (tone === "pop" || tone === "ko") && String(run?.why || "").startsWith("tear")) {
    line += " A firmer material holds together.";
  }
  const payCents = Number(last?.total_cents ?? 0) || 0;
  const offers = Array.isArray(eco?.next) ? eco.next.slice(0, 2) : [];
  const buys = offers.map((o) => ({
    key: o.key,
    label: `${o.name}${o.tier ? `: ${o.tier}` : ""}`,
    detail: o.kind === "gear" ? `${o.now} to ${o.next}` : `${o.now} to ${o.next}`,
    price: Number(o.price) || 0,
    ok: (Number(moneyCents) || 0) >= Math.round((Number(o.price) || 0) * 100),
  }));
  const cleared = tone === "clear";
  const next = levelIdx + 1 < levelCount && (levelIdx + 1 < levelsOpen || cleared);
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
