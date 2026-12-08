/**
 * Pure control metadata, gesture classification, nail marker hit-testing,
 * and first-play guide state machine (zero DOM / Three.js dependencies so
 * Node unit tests verify every rule directly).
 */

import { MARKER_KIND } from "./protocol.js";

export const GUIDE_STORAGE_KEY = "squishy_first_play_guide_v1";
export const TOUCH_ORBIT_STORAGE_KEY = "squishy_touch_orbit_v1";
export const MAX_HINT_LENGTH = 60;
export const TAP_MAX_DURATION_MS = 180;
export const TAP_MAX_MOVE_PX = 10;
export const TWO_FINGER_SIMULTANEOUS_MS = 100;
export const TWO_FINGER_DEADZONE_PX = 10;
export const DOUBLE_TAP_MAX_MS = 400;
export const DOUBLE_TAP_MAX_DIST_PX = 44;

/**
 * Complete metadata for every protocol tool (ids 0..18).
 * Protocol ids and names never change; only UI labels, icons, and hints live here.
 * Every hint is <= 60 characters, and coarse-pointer hints never use the word "click".
 */
export const CONTROL_META = Object.freeze({
  grab: Object.freeze({
    id: 0,
    name: "grab",
    label: "Hand",
    icon: "hand",
    kind: "pointer",
    gesture: "tap_drag",
    hintCoarse: "Drag Boop to grab & throw; tap to nudge",
    hintFine: "Drag Boop to grab & throw; click to nudge",
    lockedSummary: "Grab and throw Boop",
  }),
  poke: Object.freeze({
    id: 1,
    name: "poke",
    label: "Slap",
    icon: "poke",
    kind: "pointer",
    gesture: "tap_swipe",
    hintCoarse: "Swipe across Boop to slap; faster = harder",
    hintFine: "Drag across Boop to slap; faster = harder",
    lockedSummary: "Swipe across Boop to slap in any direction",
  }),
  pin: Object.freeze({
    id: 2,
    name: "pin",
    label: "Nail",
    icon: "pin",
    kind: "pointer",
    gesture: "drag_nail",
    hintCoarse: "Drag Boop anywhere & let go to nail; tap nail to free",
    hintFine: "Drag Boop anywhere & release to nail; click nail to free",
    lockedSummary: "Drag Boop into the air or wall and nail in place",
  }),
  ball: Object.freeze({
    id: 3,
    name: "ball",
    label: "Ball",
    icon: "ball",
    kind: "pointer",
    gesture: "tap_slingshot",
    hintCoarse: "Pull back anywhere to aim & power, or tap Boop",
    hintFine: "Drag back anywhere to aim & power, or click Boop",
    lockedSummary: "Throw a bouncy ball at Boop",
  }),
  crate: Object.freeze({
    id: 4,
    name: "crate",
    label: "Crate",
    icon: "crate",
    kind: "pointer",
    gesture: "tap_slingshot",
    hintCoarse: "Pull back anywhere to aim & power, or tap Boop",
    hintFine: "Drag back anywhere to aim & power, or click Boop",
    lockedSummary: "Throw a heavy box at Boop",
  }),
  bowling_ball: Object.freeze({
    id: 5,
    name: "bowling_ball",
    label: "Bowling",
    icon: "bowling",
    kind: "pointer",
    gesture: "tap_slingshot",
    hintCoarse: "Pull back anywhere to aim & power, or tap Boop",
    hintFine: "Drag back anywhere to aim & power, or click Boop",
    lockedSummary: "Throw a heavy bowling ball",
  }),
  bat: Object.freeze({
    id: 6,
    name: "bat",
    label: "Bat",
    icon: "bat",
    kind: "pointer",
    gesture: "drag",
    hintCoarse: "Drag across Boop to swing bat; faster = harder",
    hintFine: "Drag across Boop to swing bat; faster = harder",
    lockedSummary: "Swing a weighted bat through Boop",
  }),
  gravity_flip: Object.freeze({
    id: 7,
    name: "gravity_flip",
    label: "Flip Gravity",
    icon: "gravity_flip",
    kind: "command",
    gesture: "toggle",
    hintCoarse: "Tap to flip gravity upside down",
    hintFine: "Click to flip gravity upside down",
    hintOnCoarse: "Gravity flipped ON — tap again for normal",
    hintOnFine: "Gravity flipped ON — click again for normal",
    lockedSummary: "Turn gravity upside down",
  }),
  zero_g: Object.freeze({
    id: 8,
    name: "zero_g",
    label: "No Gravity",
    icon: "zero_g",
    kind: "command",
    gesture: "toggle",
    hintCoarse: "Tap to turn gravity off and float",
    hintFine: "Click to turn gravity off and float",
    hintOnCoarse: "No Gravity ON — tap again for normal",
    hintOnFine: "No Gravity ON — click again for normal",
    lockedSummary: "Turn off gravity so Boop floats",
  }),
  slow_motion: Object.freeze({
    id: 9,
    name: "slow_motion",
    label: "Slow-Mo",
    icon: "slow_motion",
    kind: "command",
    gesture: "toggle",
    hintCoarse: "Tap to slow time down (0.25x)",
    hintFine: "Click to slow time down (0.25x)",
    hintOnCoarse: "Slow-Mo ON (0.25x) — tap again for normal",
    hintOnFine: "Slow-Mo ON (0.25x) — click again for normal",
    lockedSummary: "Slow down time to 0.25x speed",
  }),
  fan: Object.freeze({
    id: 10,
    name: "fan",
    label: "Fan",
    icon: "fan",
    kind: "pointer",
    gesture: "tap_drag",
    hintCoarse: "Drag anywhere to aim fan; tap fan to remove",
    hintFine: "Drag anywhere to aim fan; click fan to remove",
    lockedSummary: "Place a fan that blows Boop",
  }),
  vortex: Object.freeze({
    id: 11,
    name: "vortex",
    label: "Swirl",
    icon: "vortex",
    kind: "pointer",
    gesture: "tap",
    hintCoarse: "Tap to place swirl; tap swirl to remove",
    hintFine: "Click to place swirl; click swirl to remove",
    lockedSummary: "Place a swirl that spins Boop",
  }),
  freeze_ray: Object.freeze({
    id: 12,
    name: "freeze_ray",
    label: "Freeze",
    icon: "freeze",
    kind: "pointer",
    gesture: "hold",
    hintCoarse: "Hold on Boop to freeze that spot solid",
    hintFine: "Click & hold on Boop to freeze it solid",
    lockedSummary: "Freeze parts of Boop solid",
  }),
  soften_ray: Object.freeze({
    id: 13,
    name: "soften_ray",
    label: "Soften",
    icon: "soften",
    kind: "pointer",
    gesture: "hold",
    hintCoarse: "Hold on Boop to make that spot super soft",
    hintFine: "Click & hold on Boop to make it super soft",
    lockedSummary: "Soften parts of Boop like jelly",
  }),
  sticky: Object.freeze({
    id: 14,
    name: "sticky",
    label: "Glue Wall",
    icon: "sticky",
    kind: "pointer",
    gesture: "tap",
    hintCoarse: "Tap a wall or floor to toggle sticky glue",
    hintFine: "Click a wall or floor to toggle sticky glue",
    lockedSummary: "Make a wall or floor sticky",
  }),
  blade: Object.freeze({
    id: 15,
    name: "blade",
    label: "Blade",
    icon: "blade",
    kind: "pointer",
    gesture: "drag",
    hintCoarse: "Drag across Boop to slice",
    hintFine: "Click and drag across Boop to slice",
    lockedSummary: "Drag across Boop to slice",
  }),
  shockwave: Object.freeze({
    id: 16,
    name: "shockwave",
    label: "Blast",
    icon: "shockwave",
    kind: "pointer",
    gesture: "tap",
    hintCoarse: "Tap anywhere to fire a shockwave blast",
    hintFine: "Click anywhere to fire a shockwave blast",
    lockedSummary: "Fire a shockwave blast",
  }),
  heal: Object.freeze({
    id: 17,
    name: "heal",
    label: "Heal",
    icon: "heal",
    kind: "command",
    gesture: "tap",
    hintCoarse: "Tap to heal Boop back to normal",
    hintFine: "Click to heal Boop back to normal",
    hintOnCoarse: "Boop healed back to normal",
    hintOnFine: "Boop healed back to normal",
    lockedSummary: "Heal Boop back to whole",
  }),
  second_body: Object.freeze({
    id: 18,
    name: "second_body",
    label: "2 Boops",
    icon: "second_body",
    kind: "command",
    gesture: "toggle",
    hintCoarse: "Tap to add a second Boop",
    hintFine: "Click to add a second Boop",
    hintOnCoarse: "2 Boops ON — tap again for 1 Boop",
    hintOnFine: "2 Boops ON — click again for 1 Boop",
    lockedSummary: "Add a second Boop to the room",
  }),
});

/** Lookup map by numeric protocol id -> CONTROL_META entry. */
export const CONTROL_META_BY_ID = Object.freeze(
  Object.fromEntries(Object.values(CONTROL_META).map((m) => [m.id, m]))
);

/**
 * Look up tool metadata by numeric protocol id or protocol name.
 * @param {number | string} toolIdOrName
 */
export function getControlMeta(toolIdOrName) {
  if (typeof toolIdOrName === "number") {
    return CONTROL_META_BY_ID[toolIdOrName] || null;
  }
  if (typeof toolIdOrName === "string") {
    return CONTROL_META[toolIdOrName] || null;
  }
  return null;
}

/**
 * Plain human-readable tool label (10-year-old clarity).
 * @param {number | string} toolIdOrName
 */
export function getToolLabel(toolIdOrName) {
  const meta = getControlMeta(toolIdOrName);
  if (meta) return meta.label;
  return String(toolIdOrName || "").replace(/_/g, " ");
}

/**
 * Return the one-line selection/toggle hint for any tool (guaranteed <= 60 chars,
 * and guaranteed free of the word "click" when `coarse` is true).
 *
 * @param {number | string} toolIdOrName
 * @param {{ coarse?: boolean, isOn?: boolean }} [opts]
 * @returns {string}
 */
export function getToolHint(toolIdOrName, opts = {}) {
  const meta = getControlMeta(toolIdOrName);
  if (!meta) return "";
  const coarse = Boolean(opts.coarse);
  let text = "";
  if (meta.kind === "command" && opts.isOn) {
    text = coarse ? meta.hintOnCoarse || meta.hintCoarse : meta.hintOnFine || meta.hintFine;
  } else {
    text = coarse ? meta.hintCoarse : meta.hintFine;
  }
  if (coarse) {
    text = text.replace(/\bclicks?\b/gi, (m) => (m[0] === "C" ? "Tap" : "tap"));
  }
  return text.length > MAX_HINT_LENGTH ? text.slice(0, MAX_HINT_LENGTH) : text;
}

/**
 * Build a concise locked-tool hint (<= 60 chars) explaining what the tool does and its price.
 * @param {number | string} toolIdOrName
 * @param {{ price?: number, currency?: string, affordable?: boolean, coarse?: boolean }} [opts]
 */
export function getLockedToolHint(toolIdOrName, opts = {}) {
  const meta = getControlMeta(toolIdOrName);
  const label = meta ? meta.label : getToolLabel(toolIdOrName);
  const cur = opts.currency || "$";
  const priceStr = opts.price != null ? `${cur}${Math.round(opts.price)}` : "";
  const verb = opts.coarse ? "Tap" : "Click";
  if (opts.affordable && priceStr) {
    const msg = `${verb} ${label} again to buy (${priceStr})`;
    return msg.length > MAX_HINT_LENGTH ? msg.slice(0, MAX_HINT_LENGTH) : msg;
  }
  const summary = meta?.lockedSummary || "Unlock in the shop";
  const msg = priceStr ? `${label} (${priceStr}): ${summary}` : `${label}: ${summary}`;
  return msg.length > MAX_HINT_LENGTH ? `${msg.slice(0, MAX_HINT_LENGTH - 1)}…` : msg;
}

/**
 * Whether a tool button should be hidden from the visible palette because it is
 * merged into another tool (e.g. Poke is merged into Hand unless selected via key W).
 * @param {string} toolName
 * @param {number} activeToolId
 */
export function isToolMergedOutOfPalette(toolName, activeToolId) {
  const meta = CONTROL_META[toolName];
  if (!meta || !meta.mergedInto) return false;
  return activeToolId !== meta.id;
}

/**
 * Find the closest active PIN marker (`MARKER_KIND.PIN`) in screen CSS pixels
 * within `radiusPx` of `(clientX, clientY)`.
 *
 * @param {{
 *   clientX: number,
 *   clientY: number,
 *   radiusPx: number,
 *   markers: Array<{ kind: number, slot: number, point: number[], target: number[] }> | null | undefined,
 *   projectFn: (x: number, y: number, z: number) => { x: number, y: number, z?: number } | null,
 * }} opts
 * @returns {{ marker: any, distPx: number, screenX: number, screenY: number } | null}
 */
export function findNearestNailMarker(opts) {
  const { clientX, clientY, radiusPx, markers, projectFn } = opts || {};
  if (!markers || !markers.length || typeof projectFn !== "function" || !(radiusPx > 0)) {
    return null;
  }
  const r2 = radiusPx * radiusPx;
  let best = null;
  let bestD2 = r2;
  for (let i = 0; i < markers.length; i++) {
    const m = markers[i];
    if (!m || m.kind !== MARKER_KIND.PIN || !m.target) continue;
    const sp = projectFn(m.target[0], m.target[1], m.target[2]);
    if (!sp || !Number.isFinite(sp.x) || !Number.isFinite(sp.y)) continue;
    const dx = sp.x - clientX;
    const dy = sp.y - clientY;
    const d2 = dx * dx + dy * dy;
    if (d2 <= bestD2) {
      bestD2 = d2;
      best = { marker: m, distPx: Math.sqrt(d2), screenX: sp.x, screenY: sp.y };
    }
  }
  return best;
}

/**
 * Decide what action starts on `pointerdown` for Hand (0) and Nail (2).
 *
 * - Hand (0):
 *   - If touching an existing nail marker directly -> `"pending_nail_remove"` (tap removes nail, drag grabs Boop if on Boop)
 *   - If touching Boop -> `"grab_or_tap_poke"` (starts zero-latency grab immediately; quick tap converts to poke!)
 *   - Otherwise -> `"empty_or_swipe_slap"` (a fast single-finger swipe across Boop slaps!)
 * - Nail (2):
 *   - If touching an existing nail marker -> `"remove_nail"` (immediate clean removal)
 *   - If touching Boop and NO nails exist -> `"place_nail"` (immediate nail drive)
 *   - If touching Boop and >=1 nail exists -> `"nail_grab_or_add"` (starts zero-latency grab so dragging immediately pulls/stretches/rips Boop without switching tools; a quick tap drives an extra nail!)
 *   - Otherwise -> `"none"`
 *
 * @param {{
 *   activeTool: number,
 *   pickedBody: boolean,
 *   nearNail: boolean,
 *   hasActiveNail: boolean,
 * }} opts
 * @returns {"grab_or_tap_poke" | "pending_nail_remove" | "empty_or_swipe_slap" | "remove_nail" | "place_nail" | "nail_grab_or_add" | "passthrough"}
 */
export function decidePointerDownMode(opts) {
  const { activeTool, pickedBody, nearNail, hasActiveNail } = opts;
  if (activeTool === 0) {
    if (nearNail) return "pending_nail_remove";
    if (pickedBody) return "grab_or_tap_poke";
    return "empty_or_swipe_slap";
  }
  if (activeTool === 2) {
    if (nearNail) return "pending_nail_remove";
    if (pickedBody) return "drag_nail";
    return "passthrough";
  }
  return "passthrough";
}

/**
 * Decide whether a completed press-release gesture qualifies as a clean tap
 * (`<= 180 ms` and movement `< 10 px`).
 *
 * @param {{
 *   durationMs: number,
 *   maxMovePx: number,
 *   isCancel?: boolean,
 *   maxDurationMs?: number,
 *   maxMoveLimitPx?: number,
 * }} opts
 */
export function isQuickTap(opts) {
  if (opts.isCancel) return false;
  const maxDur = opts.maxDurationMs ?? TAP_MAX_DURATION_MS;
  const maxMove = opts.maxMoveLimitPx ?? TAP_MAX_MOVE_PX;
  return (
    Number.isFinite(opts.durationMs) &&
    Number.isFinite(opts.maxMovePx) &&
    opts.durationMs >= 0 &&
    opts.durationMs <= maxDur &&
    opts.maxMovePx < maxMove
  );
}

/**
 * Decide what happens on `pointerup` given the down mode and gesture measurements.
 *
 * @param {{
 *   downMode: string,
 *   durationMs: number,
 *   maxMovePx: number,
 *   isCancel?: boolean,
 * }} opts
 * @returns {"poke" | "place_nail" | "remove_nail" | "release_grab" | "none"}
 */
export function decidePointerUpOutcome(opts) {
  const tap = isQuickTap(opts);
  if (opts.downMode === "grab_or_tap_poke") {
    return tap ? "poke" : "release_grab";
  }
  if (opts.downMode === "nail_grab_or_add") {
    return tap ? "place_nail" : "release_grab";
  }
  if (opts.downMode === "pending_nail_remove") {
    return tap ? "remove_nail" : "release_grab";
  }
  return "none";
}

/**
 * 3-step non-blocking first-play guide (Gate D).
 * Steps complete automatically when the player performs each action:
 *   0: Drag Boop to move
 *   1: Flick Boop to throw
 *   2: Tap / Click Boop to poke
 */
export const GUIDE_STEPS = Object.freeze([
  Object.freeze({
    id: "drag",
    index: 0,
    coarseText: "1/3 · Drag Boop to move",
    fineText: "1/3 · Drag Boop to move",
  }),
  Object.freeze({
    id: "flick",
    index: 1,
    coarseText: "2/3 · Flick Boop to throw",
    fineText: "2/3 · Flick Boop to throw",
  }),
  Object.freeze({
    id: "poke",
    index: 2,
    coarseText: "3/3 · Tap Boop to nudge",
    fineText: "3/3 · Click Boop to nudge",
  }),
]);

export class FirstPlayGuideController {
  /**
   * @param {{ storage?: { getItem: (k: string) => string | null, setItem: (k: string, v: string) => void } | null, coarse?: boolean }} [opts]
   */
  constructor(opts = {}) {
    this.storage = opts.storage ?? null;
    this.coarse = Boolean(opts.coarse);
    this.stepIndex = 0;
    this.done = false;
    this._load();
  }

  _load() {
    if (!this.storage) return;
    try {
      const val = this.storage.getItem(GUIDE_STORAGE_KEY);
      if (val === "done") {
        this.done = true;
        this.stepIndex = GUIDE_STEPS.length;
      }
    } catch {
      // Storage blocked (private browsing / sandboxed iframe): stay active in memory
    }
  }

  _persistDone() {
    if (!this.storage) return;
    try {
      this.storage.setItem(GUIDE_STORAGE_KEY, "done");
    } catch {
      // ignore storage errors
    }
  }

  /** @returns {{ visible: boolean, done: boolean, stepIndex: number, stepId: string | null, totalSteps: number, text: string }} */
  getState() {
    if (this.done || this.stepIndex >= GUIDE_STEPS.length) {
      return {
        visible: false,
        done: true,
        stepIndex: GUIDE_STEPS.length,
        stepId: null,
        totalSteps: GUIDE_STEPS.length,
        text: "",
      };
    }
    const step = GUIDE_STEPS[this.stepIndex];
    return {
      visible: true,
      done: false,
      stepIndex: this.stepIndex,
      stepId: step.id,
      totalSteps: GUIDE_STEPS.length,
      text: this.coarse ? step.coarseText : step.fineText,
    };
  }

  /**
   * Notify the guide that the player performed a real action.
   * Returns true if the guide advanced or finished.
   * @param {"drag" | "flick" | "poke"} action
   */
  recordAction(action) {
    if (this.done || this.stepIndex >= GUIDE_STEPS.length) return false;
    const expected = GUIDE_STEPS[this.stepIndex].id;
    if (action !== expected) return false;
    this.stepIndex += 1;
    if (this.stepIndex >= GUIDE_STEPS.length) {
      this.done = true;
      this._persistDone();
    }
    return true;
  }

  skip() {
    if (this.done) return false;
    this.done = true;
    this.stepIndex = GUIDE_STEPS.length;
    this._persistDone();
    return true;
  }

  reset() {
    this.done = false;
    this.stepIndex = 0;
    if (this.storage) {
      try {
        if (typeof this.storage.removeItem === "function") {
          this.storage.removeItem(GUIDE_STORAGE_KEY);
        } else {
          this.storage.setItem(GUIDE_STORAGE_KEY, "");
        }
      } catch {
        // ignore
      }
    }
  }
}

/**
 * Pure two-finger camera gesture classifier (Gate K).
 *
 * Separates pinch-zoom from two-finger pan with a crisp deadzone so that:
 * - A pinch NEVER pans or orbits the camera by accident.
 * - A two-finger drag NEVER zooms (or orbits, unless `touchOrbit` is explicitly enabled).
 * - Movement stops the exact frame the fingers stop (zero inertia).
 */
export function createTwoFingerSession(x1, y1, x2, y2, nowMs = 0) {
  const midX = (x1 + x2) * 0.5;
  const midY = (y1 + y2) * 0.5;
  const dist = Math.hypot(x1 - x2, y1 - y2);
  return {
    startX1: x1,
    startY1: y1,
    startX2: x2,
    startY2: y2,
    lastX1: x1,
    lastY1: y1,
    lastX2: x2,
    lastY2: y2,
    moves1: 0,
    moves2: 0,
    startMs: nowMs,
    startMidX: midX,
    startMidY: midY,
    startDist: dist,
    lastMidX: midX,
    lastMidY: midY,
    lastDist: dist,
    /** @type {null | "pinch" | "pan"} */
    lockedMode: null,
  };
}

/**
 * Advance a two-finger camera session by one move sample with BOTH finger positions.
 *
 * Uses per-finger displacement vectors `v1 = p1 - p1Start` and `v2 = p2 - p2Start`
 * plus per-finger move counts so browser-dispatched sequential `pointermove` events
 * (finger 1 then finger 2, even at slow frame rates) NEVER misclassify a two-finger
 * parallel pan as a pinch.
 *
 * Returns `{ action: "none" | "zoom" | "pan" | "orbit", dx, dy, dDist, lockedMode }`.
 */
export function stepTwoFingerSession(session, x1, y1, x2, y2, opts = {}) {
  const deadzone = opts.deadzonePx ?? TWO_FINGER_DEADZONE_PX;
  const touchOrbit = Boolean(opts.touchOrbit);
  const nowMs = opts.nowMs ?? session.startMs;

  if (Math.hypot(x1 - session.lastX1, y1 - session.lastY1) > 0.5) {
    session.moves1 += 1;
    session.lastX1 = x1;
    session.lastY1 = y1;
  }
  if (Math.hypot(x2 - session.lastX2, y2 - session.lastY2) > 0.5) {
    session.moves2 += 1;
    session.lastX2 = x2;
    session.lastY2 = y2;
  }

  const midX = (x1 + x2) * 0.5;
  const midY = (y1 + y2) * 0.5;
  const dist = Math.hypot(x1 - x2, y1 - y2);

  if (session.lockedMode === null) {
    const v1x = x1 - session.startX1;
    const v1y = y1 - session.startY1;
    const v2x = x2 - session.startX2;
    const v2y = y2 - session.startY2;
    const m1 = Math.hypot(v1x, v1y);
    const m2 = Math.hypot(v2x, v2y);
    const minMove = Math.min(m1, m2);
    const maxMove = Math.max(m1, m2);
    const cumMid = Math.hypot(midX - session.startMidX, midY - session.startMidY);
    const cumDist = Math.abs(dist - session.startDist);
    const soloMoves = Math.abs(session.moves1 - session.moves2);

    if (minMove >= Math.max(6, deadzone * 0.7)) {
      // Both fingers have clearly moved: parallel (dot > 0) => pan, opposing (dot <= 0) => pinch!
      const dot = v1x * v2x + v1y * v2y;
      const cos = dot / Math.max(1e-6, m1 * m2);
      session.lockedMode = cos > 0.35 ? "pan" : "pinch";
    } else if (
      minMove < 3 &&
      soloMoves >= 3 &&
      nowMs - session.startMs >= 90 &&
      maxMove >= deadzone * 2.2
    ) {
      // Genuine one-finger-anchored pinch (one thumb steady over >= 3 events while other spreads)
      session.lockedMode = cumDist >= cumMid * 0.85 ? "pinch" : "pan";
    } else {
      return { action: "none", dx: 0, dy: 0, dDist: 0, lockedMode: null };
    }

    const dx = midX - session.startMidX;
    const dy = midY - session.startMidY;
    const dDist = dist - session.startDist;
    session.lastMidX = midX;
    session.lastMidY = midY;
    session.lastDist = dist;
    if (session.lockedMode === "pinch") {
      return { action: "zoom", dx: 0, dy: 0, dDist, lockedMode: "pinch" };
    }
    return { action: touchOrbit ? "orbit" : "pan", dx, dy, dDist: 0, lockedMode: "pan" };
  }

  const dx = midX - session.lastMidX;
  const dy = midY - session.lastMidY;
  const dDist = dist - session.lastDist;
  session.lastMidX = midX;
  session.lastMidY = midY;
  session.lastDist = dist;

  if (session.lockedMode === "pinch") {
    return { action: "zoom", dx: 0, dy: 0, dDist, lockedMode: "pinch" };
  }
  return { action: touchOrbit ? "orbit" : "pan", dx, dy, dDist: 0, lockedMode: "pan" };
}

/**
 * Decide whether a second finger landing should yield to a two-finger camera gesture
 * (simultaneous pinch/pan even if finger 1 landed on Boop) vs. be ignored so it
 * never breaks an already-held active grab/prop (Gate K + preview_phone rule).
 *
 * @param {{
 *   isHolding: boolean,
 *   firstFingerAgeMs: number,
 *   firstFingerMovePx: number,
 *   simultaneousWindowMs?: number,
 * }} opts
 * @returns {"keep_grab" | "start_camera"}
 */
export function decideSecondFingerAction(opts) {
  if (!opts.isHolding) return "start_camera";
  if (opts.serverConfirmedHold) return "keep_grab";
  const winMs = opts.simultaneousWindowMs ?? TWO_FINGER_SIMULTANEOUS_MS;
  if (
    Number.isFinite(opts.firstFingerAgeMs) &&
    opts.firstFingerAgeMs <= winMs &&
    Number.isFinite(opts.firstFingerMovePx) &&
    opts.firstFingerMovePx < 12
  ) {
    return "start_camera";
  }
  return "keep_grab";
}

/**
 * Detect a clean double-tap on empty space to reset camera to fitted view.
 * @param {{ nowMs: number, x: number, y: number, prevTap: { tMs: number, x: number, y: number } | null }} opts
 */
export function isEmptyDoubleTap(opts) {
  const { nowMs, x, y, prevTap } = opts;
  if (!prevTap) return false;
  const dt = nowMs - prevTap.tMs;
  if (dt < 0 || dt > DOUBLE_TAP_MAX_MS) return false;
  return Math.hypot(x - prevTap.x, y - prevTap.y) <= DOUBLE_TAP_MAX_DIST_PX;
}

/**
 * How the charge ring of a charged throw looks. The charge comes from the server
 * (marker kind 6, docs/PROTOCOL.md section 8.3). The client never measures the hold.
 * @param {number} charge 0 to 1
 * @param {number} speedMps the launch speed at this charge (m/s)
 * @returns {{sweep: number, color: string, width: number, full: boolean, label: string}}
 */
export function chargeRingStyle(charge, speedMps) {
  const c = Number.isFinite(charge) ? Math.max(0, Math.min(1, charge)) : 0;
  const full = c >= 0.995;
  // Amber at the start, red at full charge.
  const hue = Math.round(42 - 42 * c);
  const speed = Number.isFinite(speedMps) && speedMps > 0 ? Math.round(speedMps) : 0;
  return {
    sweep: c * Math.PI * 2,
    color: `hsl(${hue}, 92%, ${full ? 48 : 52}%)`,
    width: full ? 6 : 4.5,
    full,
    label: speed > 0 ? `${speed} m/s` : "",
  };
}

/**
 * Speed numbers next to the finger while aiming, slapping or swinging, and on
 * the charge ring. Off: the owner wants no numbers over the play space
 * (2026-12-07). The aim's colour, width and tremble show the speed instead.
 */
export const AIM_SPEED_NUMBERS = false;

export const SLINGSHOT_PULL_MIN_PX = 16;
// The pulls are set for a mouse on a desktop screen (CSS px, a short side of
// SLINGSHOT_REF_SHORT_PX or more): the sane speed at a 200 px pull. A pull past
// it has no felt ceiling (docs/MVP.md, the play room has no caps): the speed
// grows by e for each SLINGSHOT_OVER_PX more, so the safety limit (400 m/s)
// comes at about 520 px, a long drag on a 1280 x 720 screen. A smaller screen
// scales both pulls by its short side (slingshotPxScale), so touch still works.
export const SLINGSHOT_PULL_MAX_PX = 200;
export const SLINGSHOT_OVER_PX = 128;
export const SLINGSHOT_REF_SHORT_PX = 720;

/**
 * The scale of the slingshot pulls for a view of this size (CSS px): 1 on a
 * desktop screen, less on a smaller one (not below 0.4).
 * @param {number} viewW
 * @param {number} viewH
 */
export function slingshotPxScale(viewW, viewH) {
  const s = Math.min(Number(viewW), Number(viewH));
  if (!Number.isFinite(s) || s <= 0) return 1;
  return Math.max(0.4, Math.min(1, s / SLINGSHOT_REF_SHORT_PX));
}
export const SLINGSHOT_CANCEL_PX = 14;
export const SLINGSHOT_SPEEDS = Object.freeze({
  3: Object.freeze([6.2, 30.0]), // ball
  4: Object.freeze([5.4, 26.0]), // crate
  5: Object.freeze([5.8, 32.0]), // bowling_ball
});
// Fallbacks of HELLO.charged_throw.sane_speed and .speed_cap (server/limits.py).
export const SANE_SPEED_MS = 32.0;
export const SAFETY_SPEED_MS = 400.0;
// The hand's fling has no felt cap either (server/toy_backend.py HAND_SANE_MS,
// HAND_GAIN_MS): these mirror it for the preview arc only.
export const HAND_SANE_MS = 12.0;
export const HAND_GAIN_MS = 4.0;

/**
 * The sane speed and the safety limit of a throw (m/s), from HELLO.charged_throw.
 * @param {object | null | undefined} chargedThrow
 * @returns {{sane: number, safety: number}}
 */
export function getThrowLimits(chargedThrow = null) {
  const sane = Number(chargedThrow?.sane_speed);
  const safety = Number(chargedThrow?.speed_cap);
  const s = Number.isFinite(sane) && sane > 0 ? sane : SANE_SPEED_MS;
  const cap = Number.isFinite(safety) && safety > s ? safety : SAFETY_SPEED_MS;
  return { sane: s, safety: cap };
}

/**
 * How far past the sane speed a throw is: 0 at or below `sane`, 1 at the safety limit (log scale).
 * @param {number} speed
 * @param {number} sane
 * @param {number} safety
 */
export function throwDanger(speed, sane = SANE_SPEED_MS, safety = SAFETY_SPEED_MS) {
  const s = Number(speed);
  if (!Number.isFinite(s) || s <= sane || safety <= sane) return 0;
  return Math.max(0, Math.min(1, Math.log(s / sane) / Math.log(safety / sane)));
}

/**
 * A hand speed with no felt ceiling, as the server makes it (server/limits.py boost_past_sane).
 * @param {number} speed
 * @param {number} sane
 * @param {number} gain
 * @param {number} safety
 */
export function boostPastSane(speed, sane = HAND_SANE_MS, gain = HAND_GAIN_MS, safety = SAFETY_SPEED_MS) {
  const s = Number(speed);
  if (!Number.isFinite(s) || s <= 0) return 0;
  if (s <= sane) return s;
  const x = s - sane;
  return Math.min(safety, sane + x * (1 + x / Math.max(1e-6, gain)));
}

/**
 * How the aim shows a throw past the sane speed, with no text: the colour goes
 * from red to violet, the lines get thicker, and the arrow itself trembles.
 * The camera never moves. Under reduced motion the arrow does not tremble.
 * @param {number} danger 0 to 1 (throwDanger)
 * @param {boolean} reducedMotion
 * @returns {{color: string | null, widthScale: number, tremblePx: number}}
 */
export function throwDangerStyle(danger, reducedMotion = false) {
  const d = Number.isFinite(danger) ? Math.max(0, Math.min(1, danger)) : 0;
  if (d <= 0) return { color: null, widthScale: 1, tremblePx: 0 };
  const hue = Math.round(360 - 72 * d) % 360;
  return {
    color: `hsl(${hue}, 95%, ${Math.round(50 + 6 * d)}%)`,
    widthScale: 1 + 1.6 * d,
    tremblePx: reducedMotion ? 0 : 0.8 + 3.2 * d,
  };
}

/**
 * The tremble of point `i` of the aim at time `tMs`: a small offset (px) that never repeats in step.
 * @param {number} i
 * @param {number} tMs
 * @param {number} amp
 * @returns {[number, number]}
 */
export function trembleOffset(i, tMs, amp) {
  if (!(amp > 0)) return [0, 0];
  const t = tMs * 0.001;
  return [
    amp * Math.sin(t * 53.0 + i * 1.7) * Math.cos(t * 17.0 + i * 0.6),
    amp * Math.sin(t * 47.0 + i * 2.3 + 1.1) * Math.cos(t * 23.0 + i * 0.9),
  ];
}

/**
 * Resolve [v0, vMax] speed bounds (m/s) for a prop tool id, reading HELLO.charged_throw when available.
 * @param {number} toolId
 * @param {object | null | undefined} chargedThrow
 * @returns {[number, number]}
 */
export function getSlingshotSpeedRange(toolId, chargedThrow = null) {
  const props = chargedThrow?.props;
  if (Array.isArray(props)) {
    const found = props.find((p) => p && p.tool === toolId);
    if (found && Number.isFinite(found.at_zero) && Number.isFinite(found.at_full)) {
      return [found.at_zero, found.at_full];
    }
  }
  const fallback = SLINGSHOT_SPEEDS[toolId] || SLINGSHOT_SPEEDS[5];
  return [fallback[0], fallback[1]];
}

/**
 * Gravity-compensated launch velocity from `start` to `aim` at exact launch magnitude `speed`
 * (mirrors `server/prop_throw.py::aim_velocity` so displayed speed matches measured speed <1%).
 */
export function computeGravityCompensatedVel(start, aim, speed, gravity, maxSpeed = 32.0) {
  const dx = aim[0] - start[0];
  const dy = aim[1] - start[1];
  const dz = aim[2] - start[2];
  const dist = Math.hypot(dx, dy, dz);
  const spd = Math.max(0.5, Math.min(maxSpeed, Number(speed) || 6.0));
  if (dist < 1e-4) return [0, 0, -spd];
  const gx = gravity?.[0] ?? 0;
  const gy = gravity?.[1] ?? -9.81;
  const gz = gravity?.[2] ?? 0;
  let t = Math.max(0.001, Math.min(0.42, dist / spd));
  let vx = (dx - 0.5 * gx * t * t) / t;
  let vy = (dy - 0.5 * gy * t * t) / t;
  let vz = (dz - 0.5 * gz * t * t) / t;
  for (let i = 0; i < 3; i++) {
    const sp = Math.hypot(vx, vy, vz);
    if (dist / spd >= 0.42 || sp < 1e-6) break;
    t = Math.max(0.001, (t * sp) / spd);
    vx = (dx - 0.5 * gx * t * t) / t;
    vy = (dy - 0.5 * gy * t * t) / t;
    vz = (dz - 0.5 * gz * t * t) / t;
  }
  const sp = Math.hypot(vx, vy, vz);
  if (sp > maxSpeed && sp > 1e-6) {
    const s = maxSpeed / sp;
    vx *= s;
    vy *= s;
    vz *= s;
  }
  return [vx, vy, vz];
}

/**
 * Unified slingshot throw solver for Ball (3), Crate (4), and Bowling Ball (5).
 *
 * - Quick tap (< SLINGSHOT_PULL_MIN_PX): fires camera-side tap throw directly at `aimWorld`.
 * - Press on Boop + pull back: front-into-screen slingshot aimed at `aimWorld` with pull-controlled force.
 * - Press in open space (left/right/above Boop) + pull back: launches from `startWorld` along opposite of pull.
 * - Pull out (>= 18 px) then return inside SLINGSHOT_CANCEL_PX: cancels cleanly with zero throw.
 */
export function computeSlingshotLaunch({
  toolId,
  pressX,
  pressY,
  curX,
  curY,
  maxPullPx,
  pressedOnBoop,
  startWorld,
  camSideStart,
  aimWorld,
  camRight,
  camUp,
  gravity,
  roomMin,
  roomMax,
  propRadius = 0.08,
  chargedThrow = null,
  pxScale = 1,
  aimSolver = null,
}) {
  const [v0, vFull] = getSlingshotSpeedRange(toolId, chargedThrow);
  // The aim at a point: the solver of the server's path (gravity, drag, fans) when given.
  const aimAt = (startPos, aim, speed, maxSpeed) => {
    if (typeof aimSolver === "function") {
      const r = aimSolver(startPos, aim, speed, maxSpeed);
      if (r && Array.isArray(r.vel)) return r;
    }
    return { vel: computeGravityCompensatedVel(startPos, aim, speed, gravity, maxSpeed), t: null };
  };
  const k = Number.isFinite(pxScale) && pxScale > 0 ? pxScale : 1;
  const pullMaxPx = SLINGSHOT_PULL_MAX_PX * k;
  const overPerE = SLINGSHOT_OVER_PX * k;
  const { sane, safety } = getThrowLimits(chargedThrow);
  const dx = pressX - curX;
  const dy = pressY - curY;
  const pullPx = Math.hypot(dx, dy);
  const peakPull = Math.max(pullPx, Number(maxPullPx) || 0);

  const clampStart = (pt) => {
    const pad = propRadius + 0.006;
    const lo = roomMin || [-1.2, 0.0, -0.8];
    const hi = roomMax || [1.2, 1.5, 0.8];
    return [
      Math.max(lo[0] + pad, Math.min(hi[0] - pad, pt[0])),
      Math.max(lo[1] + pad, Math.min(hi[1] - pad, pt[1])),
      Math.max(lo[2] + pad, Math.min(hi[2] - pad, pt[2])),
    ];
  };

  if (peakPull >= 18 && pullPx < SLINGSHOT_CANCEL_PX) {
    return {
      mode: "cancel",
      cancelled: true,
      charge: 0,
      speed: 0,
      danger: 0,
      pullPx,
      startPos: clampStart(pressedOnBoop ? camSideStart : startWorld),
      vel: [0, 0, 0],
      aimWorld,
    };
  }

  if (peakPull < SLINGSHOT_PULL_MIN_PX) {
    const startPos = clampStart(camSideStart);
    const { vel, t } = aimAt(startPos, aimWorld, v0, vFull);
    return {
      mode: "tap",
      cancelled: false,
      charge: 0,
      speed: Math.hypot(vel[0], vel[1], vel[2]),
      danger: 0,
      pullPx,
      startPos,
      vel,
      aimWorld,
      aimT: t,
    };
  }

  const charge = Math.max(
    0,
    Math.min(1, (pullPx - SLINGSHOT_PULL_MIN_PX) / Math.max(1, pullMaxPx - SLINGSHOT_PULL_MIN_PX))
  );
  // No felt ceiling: past the full pull, the speed keeps growing, fast.
  const overPx = Math.max(0, pullPx - pullMaxPx);
  const speed =
    overPx > 0 ? Math.min(safety, vFull * Math.exp(overPx / overPerE)) : v0 + (vFull - v0) * charge;
  const danger = throwDanger(speed, sane, safety);

  if (pressedOnBoop) {
    const startPos = clampStart(camSideStart);
    const { vel, t } = aimAt(startPos, aimWorld, speed, safety);
    return {
      mode: "front_slingshot",
      cancelled: false,
      charge,
      speed: Math.hypot(vel[0], vel[1], vel[2]),
      danger,
      pullPx,
      startPos,
      vel,
      aimWorld,
      aimT: t,
    };
  }

  // Open-space slingshot: launch from press point in Boop's depth plane along opposite of pull-back
  const startPos = clampStart(startWorld);
  const ux = pullPx > 1e-4 ? dx / pullPx : 1;
  const uy = pullPx > 1e-4 ? dy / pullPx : 0;
  // Screen +y points down, so world direction is +camRight * ux - camUp * uy
  let lx = camRight[0] * ux - camUp[0] * uy;
  let ly = camRight[1] * ux - camUp[1] * uy;
  let lz = camRight[2] * ux - camUp[2] * uy;
  const ln = Math.hypot(lx, ly, lz);
  if (ln > 1e-6) {
    lx /= ln;
    ly /= ln;
    lz /= ln;
  } else {
    lx = 1;
    ly = 0;
    lz = 0;
  }
  const vel = [lx * speed, ly * speed, lz * speed];
  return {
    mode: "side_slingshot",
    cancelled: false,
    charge,
    speed,
    danger,
    pullPx,
    startPos,
    vel,
    aimWorld: null,
  };
}

/**
 * How a thrown prop flies on the server, one substep at a time (server/toy_backend.py
 * `_step_props`): gravity, then the air of the room's fans, then the drag, then the move.
 * The aim line flies its prop with the same steps, so the line that the player sees is
 * the path that the prop takes. HELLO gives `dt` and `charged_throw.flight.drag`; these
 * are the numbers of the CPU stand-in when HELLO gives none.
 */
export const PROP_FLIGHT = Object.freeze({ dt: 1 / 300, drag: 0.9985, contactR: 0.015 });

/** The fan constants of server/room_build.py (SCENE.room.tune.fan gives the live ones). */
export const FAN_AIR = Object.freeze({
  reach: 2.6,
  mouth_w: 0.16,
  spread: 0.12,
  force_prop: 24.0,
  centre_k: 22.0,
  lat_damp: 3.0,
});

/**
 * The pieces of the room as the flight of a prop sees them (server/room_build.py `Piece`).
 * A piece is a capsule in the x-y plane through the whole depth: centre (x, y), axis u,
 * face n, half length hl, half thickness r. A fan also blows.
 * @param {any[]} pieces SCENE.pieces
 * @param {Record<string, any>} kinds SCENE.room.kinds
 * @param {any} [tuneFan] SCENE.room.tune.fan
 */
export function flightPieces(pieces, kinds, tuneFan = null) {
  const out = [];
  if (!Array.isArray(pieces)) return out;
  const air = { ...FAN_AIR, ...(tuneFan || {}) };
  for (const p of pieces) {
    if (!p || p.on === false || !Array.isArray(p.pos)) continue;
    const spec = (kinds && kinds[p.kind]) || null;
    const size = Number.isFinite(p.size) && p.size > 0 ? p.size : 1;
    const power = Number.isFinite(p.power) && p.power > 0 ? p.power : 1;
    const a = Number(p.angle) || 0;
    const segment = p.kind === "plank" || p.kind === "spikes" || p.kind === "pad" || p.kind === "foam";
    const len = Number(p.length) || 0;
    const fp = {
      id: p.id,
      kind: p.kind,
      x: p.pos[0],
      y: p.pos[1],
      ux: Math.cos(a),
      uy: Math.sin(a),
      nx: -Math.sin(a),
      ny: Math.cos(a),
      hl: 0.5 * len * (segment ? 1 : size),
      r: (spec && Number.isFinite(spec.r) ? spec.r : 0.03) * size,
      fan: null,
    };
    if (p.kind === "fan") {
      fp.fan = {
        reach: air.reach * size,
        mouthW: air.mouth_w * size,
        spread: air.spread,
        forceProp: air.force_prop,
        centreK: air.centre_k,
        latDamp: air.lat_damp,
        power,
        size,
      };
    }
    out.push(fp);
  }
  return out;
}

/**
 * The push of one fan on a prop in one substep: [dvx, dvy] (server/room_build.py `air_prop`).
 */
export function fanAirOnProp(fp, px, py, vx, vy, mass, dt) {
  const f = fp.fan;
  if (!f) return null;
  const mx = fp.x + fp.nx * fp.r;
  const my = fp.y + fp.ny * fp.r;
  const d = (px - mx) * fp.nx + (py - my) * fp.ny;
  if (d < -0.05 || d > f.reach) return null;
  const lat = (px - mx) * fp.ux + (py - my) * fp.uy;
  const width = f.mouthW + Math.max(0, d) * f.spread;
  if (Math.abs(lat) > width * 2.2) return null;
  const fall = Math.pow(1 - Math.max(0, d) / f.reach, 0.7);
  const gauss = Math.exp(-((lat / width) ** 2));
  const fs = f.power;
  const m = Math.max(0.2, mass);
  const aN = (f.forceProp * fs * fall * gauss) / m;
  const vLat = vx * fp.ux + vy * fp.uy;
  const aL = (-f.centreK * (fs / f.size) * lat - f.latDamp * fs * vLat) * fall * gauss * Math.min(1, 1.5 / m);
  return [(aN * fp.nx + aL * fp.ux) * dt, (aN * fp.ny + aL * fp.uy) * dt];
}

/** Distance from point (px, py) to the segment of a piece (its axis), in the x-y plane. */
function distToPieceAxis(fp, px, py) {
  const rx = px - fp.x;
  const ry = py - fp.y;
  const a = rx * fp.ux + ry * fp.uy;
  const b = rx * fp.nx + ry * fp.ny;
  const ca = a < -fp.hl ? -fp.hl : a > fp.hl ? fp.hl : a;
  return Math.hypot(a - ca, b);
}

/**
 * The first share s in [0, 1] of the move (x0, y0) -> (x1, y1) at which a prop of radius
 * `rad` touches piece `fp`, or -1. The move is cut in steps shorter than a quarter of the
 * contact distance, so a fast prop cannot jump over a thin plank.
 */
export function sweptHitsPiece(fp, x0, y0, x1, y1, rad) {
  const reach = fp.r + rad;
  const len = Math.hypot(x1 - x0, y1 - y0);
  // Quick reject: the whole move stays farther than the move's length plus the contact distance.
  const mx = 0.5 * (x0 + x1);
  const my = 0.5 * (y0 + y1);
  if (distToPieceAxis(fp, mx, my) > reach + 0.5 * len + 1e-6) return -1;
  if (distToPieceAxis(fp, x0, y0) <= reach) return 0;
  const n = Math.min(400, Math.max(1, Math.ceil(len / Math.max(1e-3, 0.25 * reach))));
  let prev = 0;
  for (let i = 1; i <= n; i++) {
    const s = i / n;
    if (distToPieceAxis(fp, x0 + (x1 - x0) * s, y0 + (y1 - y0) * s) <= reach) {
      let lo = prev;
      let hi = s;
      for (let k = 0; k < 12; k++) {
        const m = 0.5 * (lo + hi);
        if (distToPieceAxis(fp, x0 + (x1 - x0) * m, y0 + (y1 - y0) * m) <= reach) hi = m;
        else lo = m;
      }
      return hi;
    }
    prev = s;
  }
  return -1;
}

/**
 * How far Boop's drawn points move in `t` seconds of flight: the motion `{vel, acc, lead,
 * floorGap}` (all optional) of the drawn Boop. `lead` is how far the drawn Boop is behind the
 * server's Boop (s). `acc` is gravity while he is in the air. He never goes lower than
 * `floorGap` (the gap under his lowest point).
 */
export function boopOffset(motion, t) {
  if (!motion || !motion.vel) return [0, 0, 0];
  const tt = Math.max(0, (Number.isFinite(motion.lead) ? Math.max(0, motion.lead) : 0) + t);
  const v = motion.vel;
  const a = motion.acc || [0, 0, 0];
  const o = [v[0] * tt + 0.5 * a[0] * tt * tt, v[1] * tt + 0.5 * a[1] * tt * tt, v[2] * tt + 0.5 * a[2] * tt * tt];
  const gap = Number(motion.floorGap);
  if (Number.isFinite(gap) && o[1] < -gap) o[1] = -Math.max(0, gap);
  return o;
}

/**
 * The aim point of a prop's centre, kept inside the room by the prop's radius. The centre of
 * a prop never comes nearer to the floor or a wall than its radius. So an aim at a foot on
 * the floor (lower than the radius) aims the centre just above the floor at the foot: the
 * flight then touches the foot, and not the floor in front of it.
 *
 * @param {number[]} p
 * @param {number[]} roomMin
 * @param {number[]} roomMax
 * @param {number} radius
 */
export function clampAimToRoom(p, roomMin, roomMax, radius, margin = 0.005) {
  const r = (Number.isFinite(radius) && radius > 0 ? radius : 0) + margin;
  const out = [p[0], p[1], p[2]];
  for (let i = 0; i < 3; i++) {
    const lo = (Number.isFinite(roomMin?.[i]) ? roomMin[i] : -Infinity) + r;
    const hi = (Number.isFinite(roomMax?.[i]) ? roomMax[i] : Infinity) - r;
    if (lo <= hi) out[i] = Math.min(hi, Math.max(lo, out[i]));
  }
  return out;
}

/** How far back a mouse press may land on a moving Boop: where he was drawn in this time. */
export const PRESS_LAG_MS = 250;

/**
 * The moves of the drawn Boop on the screen in the last `maxAgeMs`, newest first.
 *
 * A player sees Boop, then presses. A moving Boop is a little farther on when the press
 * comes, so the press lands where he was a moment before. Each move (now minus then) shifts
 * the press onto the same place of Boop as he is drawn now (`pickWithLag`).
 *
 * @param {{tMs:number, x:number, y:number}[]} trail  Boop's screen centre at each frame, oldest first
 * @param {number} nowMs
 * @param {number[] | null} now  Boop's screen centre now
 * @returns {{dx:number, dy:number, lagMs:number}[]}
 */
export function pressLagShifts(trail, nowMs, now, maxAgeMs = PRESS_LAG_MS, minPx = 1) {
  const out = [];
  if (!now || !Array.isArray(trail)) return out;
  let last = null;
  for (let i = trail.length - 1; i >= 0; i--) {
    const e = trail[i];
    const age = nowMs - e.tMs;
    if (!(age >= 0)) continue;
    if (age > maxAgeMs) break;
    const dx = now[0] - e.x;
    const dy = now[1] - e.y;
    if (!Number.isFinite(dx) || !Number.isFinite(dy) || Math.hypot(dx, dy) < minPx) continue;
    if (last && Math.hypot(dx - last.dx, dy - last.dy) < minPx) continue;
    last = { dx, dy, lagMs: age };
    out.push(last);
  }
  return out;
}

/**
 * The pick of a press: on Boop as he is drawn now, or else on Boop as he was drawn a moment
 * before (the newest of `shifts` that puts the press within `tolPx` of him). `lagMs` is 0 for
 * a press on Boop as he is now.
 *
 * @param {(x:number, y:number) => ({vertex:number, distPx:number} | null)} pickAt
 * @returns {{vertex:number, distPx:number, lagMs:number} | null}
 */
export function pickWithLag(pickAt, x, y, tolPx, shifts) {
  const p0 = pickAt(x, y);
  if (p0 && p0.distPx <= tolPx) return { ...p0, lagMs: 0 };
  for (const s of shifts || []) {
    const p = pickAt(x + s.dx, y + s.dy);
    if (p && p.distPx <= tolPx) return { ...p, lagMs: s.lagMs };
  }
  return p0 ? { ...p0, lagMs: 0 } : null;
}

/**
 * Fly a thrown prop with the server's steps and find where it first touches something:
 * Boop's drawn surface, a piece, or a wall of the room. The test is swept: each substep's
 * move is tested as a moving sphere against Boop's points (the first time of touch), so a
 * prop at 400 m/s that moves 1.3 m in a substep cannot jump over him.
 *
 * `boopVel`, `boopAcc`, `floorGap` and `lead` move Boop's points while the prop flies
 * (`boopOffset`): a moving Boop is hit where he will be, not where he was drawn.
 *
 * @returns {{points:number[][], hitBoop:boolean, hitWall:boolean, hitPiece:boolean,
 *   pieceId:number|null, hitPoint:number[], hitTime:number, hitVertex:number}}
 */
export function traceBallisticHitOnBoop({
  startPos,
  vel,
  gravity,
  roomMin,
  roomMax,
  propRadius = 0.08,
  propMass = 1,
  surfPos = null,
  nVerts = 0,
  maxTime = 0.65,
  dt = PROP_FLIGHT.dt,
  drag = PROP_FLIGHT.drag,
  contactR = PROP_FLIGHT.contactR,
  pieces = null,
  boopVel = null,
  boopAcc = null,
  floorGap = Infinity,
  lead = 0,
  pointsMax = 90,
}) {
  const gx = gravity?.[0] ?? 0;
  const gy = gravity?.[1] ?? -9.81;
  const gz = gravity?.[2] ?? 0;
  const lo = roomMin || [-1.2, 0.0, -0.8];
  const hi = roomMax || [1.2, 1.5, 0.8];
  const r = Math.max(0.005, propRadius);
  const h = Number.isFinite(dt) && dt > 1e-5 ? dt : PROP_FLIGHT.dt;
  const k = Number.isFinite(drag) && drag > 0 && drag <= 1 ? drag : PROP_FLIGHT.drag;
  const R = r + Math.max(0, contactR);
  const R2 = R * R;
  const motion = { vel: boopVel, acc: boopAcc, lead, floorGap };
  const pcs = Array.isArray(pieces) ? pieces : [];
  const fans = pcs.filter((fp) => fp.fan);

  // Boop's bounding sphere (the drawn points)
  let haveBoop = Boolean(surfPos && nVerts > 0);
  let bcx = 0;
  let bcy = 0;
  let bcz = 0;
  let brad = 0;
  if (haveBoop) {
    for (let v = 0; v < nVerts; v++) {
      bcx += surfPos[v * 3];
      bcy += surfPos[v * 3 + 1];
      bcz += surfPos[v * 3 + 2];
    }
    bcx /= nVerts;
    bcy /= nVerts;
    bcz /= nVerts;
    for (let v = 0; v < nVerts; v++) {
      const d = Math.hypot(surfPos[v * 3] - bcx, surfPos[v * 3 + 1] - bcy, surfPos[v * 3 + 2] - bcz);
      if (d > brad) brad = d;
    }
    haveBoop = Number.isFinite(brad);
  }

  const nSteps = Math.max(1, Math.ceil(maxTime / h));
  const every = Math.max(1, Math.ceil(nSteps / Math.max(8, pointsMax)));
  let x = startPos[0];
  let y = startPos[1];
  let z = startPos[2];
  let vx = vel[0];
  let vy = vel[1];
  let vz = vel[2];
  const points = [[x, y, z]];
  let hitBoop = false;
  let hitWall = false;
  let hitPiece = false;
  let pieceId = null;
  let hitPoint = null;
  let hitTime = maxTime;
  let hitVertex = -1;

  for (let step = 1; step <= nSteps; step++) {
    const t0 = (step - 1) * h;
    vx += gx * h;
    vy += gy * h;
    vz += gz * h;
    for (const fp of fans) {
      const dv = fanAirOnProp(fp, x, y, vx, vy, propMass, h);
      if (dv) {
        vx += dv[0];
        vy += dv[1];
      }
    }
    vx *= k;
    vy *= k;
    vz *= k;
    const nx = x + vx * h;
    const ny = y + vy * h;
    const nz = z + vz * h;

    // The first touch in this substep: s in [0, 1] of the move
    let sBest = 2;
    let kind = "";
    let vBest = -1;

    // Walls: the prop's centre stays inside the room shrunk by its radius
    const ends = [
      [x, nx, lo[0] + r, hi[0] - r],
      [y, ny, lo[1] + r, hi[1] - r],
      [z, nz, lo[2] + r, hi[2] - r],
    ];
    for (const [a0, a1, mn, mx] of ends) {
      if (a1 < mn && a1 !== a0) {
        const s = Math.max(0, Math.min(1, (mn - a0) / (a1 - a0)));
        if (s < sBest) {
          sBest = s;
          kind = "wall";
        }
      } else if (a1 > mx && a1 !== a0) {
        const s = Math.max(0, Math.min(1, (mx - a0) / (a1 - a0)));
        if (s < sBest) {
          sBest = s;
          kind = "wall";
        }
      }
    }

    // Pieces of the room (a capsule through the whole depth)
    for (const fp of pcs) {
      const s = sweptHitsPiece(fp, x, y, nx, ny, r);
      if (s >= 0 && s < sBest) {
        sBest = s;
        kind = "piece";
        pieceId = fp.id ?? null;
      }
    }

    // Boop: a moving sphere against his points, in his own frame (he moves as `motion` says)
    if (haveBoop) {
      const o0 = boopOffset(motion, t0);
      const o1 = boopOffset(motion, t0 + h);
      const rx0 = x - o0[0];
      const ry0 = y - o0[1];
      const rz0 = z - o0[2];
      const dx = nx - x - (o1[0] - o0[0]);
      const dy = ny - y - (o1[1] - o0[1]);
      const dz = nz - z - (o1[2] - o0[2]);
      const l2 = dx * dx + dy * dy + dz * dz;
      // Near his bounding sphere at all in this move?
      const wx = bcx - rx0;
      const wy = bcy - ry0;
      const wz = bcz - rz0;
      const sc = l2 > 1e-12 ? Math.max(0, Math.min(1, (wx * dx + wy * dy + wz * dz) / l2)) : 0;
      const cx = wx - sc * dx;
      const cy = wy - sc * dy;
      const cz = wz - sc * dz;
      if (cx * cx + cy * cy + cz * cz <= (brad + R) * (brad + R)) {
        for (let v = 0; v < nVerts; v++) {
          const qx = surfPos[v * 3] - rx0;
          const qy = surfPos[v * 3 + 1] - ry0;
          const qz = surfPos[v * 3 + 2] - rz0;
          const ww = qx * qx + qy * qy + qz * qz;
          let s;
          if (ww <= R2) {
            s = 0;
          } else {
            if (l2 < 1e-12) continue;
            const wd = qx * dx + qy * dy + qz * dz;
            if (wd <= 0) continue;
            const disc = wd * wd - l2 * (ww - R2);
            if (disc < 0) continue;
            s = (wd - Math.sqrt(disc)) / l2;
            if (s < 0 || s > 1) continue;
          }
          if (s < sBest) {
            sBest = s;
            kind = "boop";
            vBest = v;
          }
        }
      }
    }

    if (sBest <= 1) {
      const px = x + (nx - x) * sBest;
      const py = y + (ny - y) * sBest;
      const pz = z + (nz - z) * sBest;
      hitTime = t0 + sBest * h;
      if (kind === "boop") {
        hitBoop = true;
        hitVertex = vBest;
        const off = boopOffset(motion, hitTime);
        hitPoint = [surfPos[vBest * 3] + off[0], surfPos[vBest * 3 + 1] + off[1], surfPos[vBest * 3 + 2] + off[2]];
        points.push([px, py, pz]);
      } else {
        if (kind === "wall") hitWall = true;
        else hitPiece = true;
        hitPoint = [px, py, pz];
        points.push(hitPoint);
      }
      if (kind !== "piece") pieceId = null;
      break;
    }
    x = nx;
    y = ny;
    z = nz;
    if (step % every === 0) points.push([x, y, z]);
  }
  if (!hitPoint) {
    hitPoint = [x, y, z];
    if (points[points.length - 1][0] !== x || points[points.length - 1][1] !== y) points.push([x, y, z]);
    hitTime = maxTime;
    pieceId = null;
  }
  return { points, hitBoop, hitWall, hitPiece, pieceId, hitPoint, hitTime, hitVertex };
}

/**
 * The launch velocity that takes a prop from `startPos` through `aim` on the server's path
 * (gravity, drag and fans), at about `speed`. It starts from the gravity aim of
 * `computeGravityCompensatedVel` and then corrects for what that aim leaves out: it flies
 * the path, finds the point nearest to `aim`, and moves the launch by the miss.
 * @returns {{vel:number[], t:number}} t: the time of flight to the aim point (s)
 */
export function solveAimVelocity({
  startPos,
  aim,
  speed,
  gravity,
  maxSpeed = 400,
  propMass = 1,
  dt = PROP_FLIGHT.dt,
  drag = PROP_FLIGHT.drag,
  pieces = null,
  iters = 4,
}) {
  let vel = computeGravityCompensatedVel(startPos, aim, speed, gravity, maxSpeed);
  const gx = gravity?.[0] ?? 0;
  const gy = gravity?.[1] ?? -9.81;
  const gz = gravity?.[2] ?? 0;
  const h = Number.isFinite(dt) && dt > 1e-5 ? dt : PROP_FLIGHT.dt;
  const k = Number.isFinite(drag) && drag > 0 && drag <= 1 ? drag : PROP_FLIGHT.drag;
  const fans = (Array.isArray(pieces) ? pieces : []).filter((fp) => fp.fan);
  const dist = Math.hypot(aim[0] - startPos[0], aim[1] - startPos[1], aim[2] - startPos[2]);
  let tAim = dist / Math.max(0.5, Math.hypot(vel[0], vel[1], vel[2]));
  for (let it = 0; it < iters; it++) {
    // Fly until the prop passes the aim point (nearest approach)
    let x = startPos[0];
    let y = startPos[1];
    let z = startPos[2];
    let vx = vel[0];
    let vy = vel[1];
    let vz = vel[2];
    let best = Infinity;
    let bx = x;
    let by = y;
    let bz = z;
    let bt = 0;
    let gain = 0; // the move of the launch velocity's effect: sum of drag^i * h
    let bGain = 0;
    let kk = 1;
    const nMax = Math.ceil(1.5 / h);
    for (let n = 1; n <= nMax; n++) {
      vx += gx * h;
      vy += gy * h;
      vz += gz * h;
      for (const fp of fans) {
        const dv = fanAirOnProp(fp, x, y, vx, vy, propMass, h);
        if (dv) {
          vx += dv[0];
          vy += dv[1];
        }
      }
      vx *= k;
      vy *= k;
      vz *= k;
      kk *= k;
      const gain0 = gain;
      gain += kk * h;
      const x0 = x;
      const y0 = y;
      const z0 = z;
      x += vx * h;
      y += vy * h;
      z += vz * h;
      // The nearest point to the aim on this substep's move (not only its end): the miss
      // is then across the path, and the correction does not change the speed.
      const sx = x - x0;
      const sy = y - y0;
      const sz = z - z0;
      const l2 = sx * sx + sy * sy + sz * sz;
      const u = l2 > 1e-12 ? Math.max(0, Math.min(1, ((aim[0] - x0) * sx + (aim[1] - y0) * sy + (aim[2] - z0) * sz) / l2)) : 1;
      const px = x0 + sx * u;
      const py = y0 + sy * u;
      const pz = z0 + sz * u;
      const d = Math.hypot(aim[0] - px, aim[1] - py, aim[2] - pz);
      if (d < best) {
        best = d;
        bx = px;
        by = py;
        bz = pz;
        bt = (n - 1 + u) * h;
        bGain = gain0 + (gain - gain0) * u;
      } else if (n * h > bt + 0.05) {
        break;
      }
    }
    tAim = bt;
    if (best < 1e-3 || bGain < 1e-6) break;
    vel = [vel[0] + (aim[0] - bx) / bGain, vel[1] + (aim[1] - by) / bGain, vel[2] + (aim[2] - bz) / bGain];
    const sp = Math.hypot(vel[0], vel[1], vel[2]);
    if (sp > maxSpeed && sp > 1e-6) vel = vel.map((c) => (c * maxSpeed) / sp);
  }
  return { vel, t: tAim };
}

/** The thrown props of the tools (tool 3 ball = kind 0, 4 crate = 1, 5 bowling ball = 2), at size 1. */
const PROP_FALLBACK = Object.freeze({
  3: { kind: 0, radius: 0.065, mass: 0.85, sizeMax: 4 },
  4: { kind: 1, radius: 0.085, mass: 2.4, sizeMax: 2 },
  5: { kind: 2, radius: 0.095, mass: 7.5, sizeMax: 3 },
});
/** The smallest size of a thrown prop (a ball becomes a marble). */
export const PROP_SIZE_MIN = 0.25;
/** Where the page keeps the player's prop sizes (one size for each prop tool). */
export const PROP_SIZE_STORAGE_KEY = "squishy.propSize.v1";
/** One press of [ or ] changes the size by this factor. */
export const PROP_SIZE_STEP = 1.25;

/** True for the tools that throw a prop. */
export function isPropTool(toolId) {
  return Object.prototype.hasOwnProperty.call(PROP_FALLBACK, toolId);
}

/** The size range of a prop tool: HELLO.charged_throw (`prop_size`, `props[].size_max`) or the stand-in's. */
export function propSizeLimits(toolId, chargedThrow = null) {
  const fb = PROP_FALLBACK[toolId] || PROP_FALLBACK[3];
  const lo = Number(chargedThrow?.prop_size?.[0]);
  const entry = (chargedThrow?.props || []).find((p) => p && p.kind === fb.kind);
  const hi = Number(entry?.size_max);
  return {
    min: Number.isFinite(lo) && lo > 0 ? lo : PROP_SIZE_MIN,
    max: Number.isFinite(hi) && hi > 0 ? hi : fb.sizeMax,
  };
}

/** A size held inside the limits of the tool (1 for a size that is not a number). */
export function clampPropSize(size, toolId, chargedThrow = null) {
  const { min, max } = propSizeLimits(toolId, chargedThrow);
  const s = Number(size);
  if (!Number.isFinite(s) || s <= 0) return 1;
  return Math.max(min, Math.min(max, s));
}

/**
 * The prop that a tool throws at a size: its kind, radius (m) and mass (kg). The mass grows
 * with the cube of the size, as on the server. `hitRadius` is the radius of the aim line's
 * contact test (a crate is a box: a sphere a little larger than its half side).
 */
export function propSpec(toolId, size = 1, chargedThrow = null) {
  const fb = PROP_FALLBACK[toolId] || PROP_FALLBACK[3];
  const entry = (chargedThrow?.props || []).find((p) => p && p.kind === fb.kind);
  const r0 = Number.isFinite(entry?.radius) && entry.radius > 0 ? entry.radius : fb.radius;
  const m0 = Number.isFinite(entry?.mass) && entry.mass > 0 ? entry.mass : fb.mass;
  const s = clampPropSize(size, toolId, chargedThrow);
  const radius = r0 * s;
  return {
    kind: fb.kind,
    size: s,
    radius,
    mass: m0 * s * s * s,
    hitRadius: fb.kind === 1 ? radius * 1.12 : radius,
  };
}

/** The place of a size on the size control: 0 at the smallest, 1 at the largest (a log scale). */
export function propSizeToDial(size, limits) {
  const lo = Math.log(limits.min);
  const hi = Math.log(limits.max);
  if (!(hi > lo)) return 0;
  const s = Math.max(limits.min, Math.min(limits.max, Number(size) || 1));
  return (Math.log(s) - lo) / (hi - lo);
}

/** The size at a place of the size control (0..1), rounded to 2 decimals. */
export function dialToPropSize(v, limits) {
  const t = Math.max(0, Math.min(1, Number(v) || 0));
  const s = Math.exp(Math.log(limits.min) + t * (Math.log(limits.max) - Math.log(limits.min)));
  return Math.round(s * 100) / 100;
}

/** One step of [ (dir -1) or ] (dir +1). Size 1 is always on a step, so the player can find it again. */
export function stepPropSize(size, dir, limits) {
  const s = Math.max(limits.min, Math.min(limits.max, Number(size) || 1));
  const n = Math.round(Math.log(s) / Math.log(PROP_SIZE_STEP)) + (dir > 0 ? 1 : -1);
  const next = Math.pow(PROP_SIZE_STEP, n);
  return Math.round(Math.max(limits.min, Math.min(limits.max, next)) * 100) / 100;
}

/** Read the saved prop sizes: {toolId: size}. Bad or missing data gives size 1. */
export function parsePropSizes(raw) {
  const out = { 3: 1, 4: 1, 5: 1 };
  if (typeof raw !== "string" || !raw) return out;
  try {
    const data = JSON.parse(raw);
    for (const t of [3, 4, 5]) {
      const v = Number(data?.[t]);
      if (Number.isFinite(v) && v > 0) out[t] = v;
    }
  } catch {
    /* a broken save: the sizes of before */
  }
  return out;
}
