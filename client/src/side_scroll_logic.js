/**
 * Side scroll of the play room view (the room builder, docs/PROTOCOL.md section 11).
 *
 * The player can make the room wider and taller than the view. The view is then
 * a window that slides over the room. Rules of the owner (docs/FEEL.md): no
 * camera shake, no roll, no sudden jump. So:
 *
 * - The view follows Boop with a calm dead zone: Boop can move about in the
 *   middle of the view and the view stays still.
 * - Each move of the view has a speed limit and an acceleration limit. It
 *   starts softly and stops softly (a trapezoid speed profile). A thrown prop
 *   or a fast Boop cannot whip the view.
 * - A manual scroll (mouse wheel, arrow keys, the hall map) sets a goal. The
 *   view eases to the goal with the same kind of profile.
 * - A drag (two fingers, the middle mouse button) moves the view with the hand.
 * - When the room gets smaller, the view eases back into it. It never cuts.
 *
 * Pure module: no DOM, no three.js. Units: metres and seconds.
 * The offset (x, y) is the shift of the view window from the start view
 * (the room of HELLO, centred on x = 0, its floor at the bottom of the view).
 */

export const SCROLL_SETTINGS = Object.freeze({
  /** Boop's centre moves this share of the view width from the view centre before the view follows. */
  deadZoneX: 0.2,
  /** The same for the height. */
  deadZoneY: 0.24,
  /** Follow: the highest speed, in view widths per second. */
  followSpeedViews: 1.2,
  /** Follow: the highest acceleration, in view widths per second squared. */
  followAccelViews: 1.5,
  /** Manual goals (wheel, keys, hall map): speed and acceleration, in view widths. */
  manualSpeedViews: 3.0,
  manualAccelViews: 7.0,
  /** A goal nearer than this (m) counts as reached. */
  arriveM: 0.0005,
});

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

/**
 * One axis of eased motion toward a goal: the speed toward the goal is at most
 * min(vMax, sqrt(2 a d)), so the motion stops softly, and the speed changes by
 * at most a * dt in one step (no jerk of the view).
 * @returns {{x:number, v:number}}
 */
export function easeAxis(x, v, goal, dt, vMax, aMax, arrive = SCROLL_SETTINGS.arriveM) {
  if (!(dt > 0)) return { x, v };
  const ad = aMax * dt;
  const slow = ad * (1 + 1e-9);
  const err = goal - x;
  if (Math.abs(err) <= arrive && Math.abs(v) <= slow) {
    return { x: goal, v: 0 };
  }
  const dir = Math.sign(err);
  // The highest speed that still stops on the goal in steps of dt, when each step
  // slows by aMax * dt: the n steps of a stop from n * ad cover ad * dt * n (n + 1) / 2.
  // A whole n: then each later step can slow by one ad at most, and the last step
  // lands on the goal. (The smooth curve sqrt(2 a d) starts to brake up to one step
  // late, and the view then reaches the goal too fast and stops in one frame.)
  const dist = Math.abs(err);
  const n = Math.floor(Math.sqrt(0.25 + (2 * dist) / (ad * dt)) - 0.5 + 1e-9);
  const landing = n < 1;
  const vStop = landing ? Math.min(ad, dist / dt) : n * ad;
  const vWant = dir * Math.min(vMax, vStop);
  const dv = clamp(vWant - v, -ad, ad);
  let nv = clamp(v + dv, -vMax, vMax);
  let nx = x + nv * dt;
  if (landing && nv === vWant && dist / dt <= vMax) {
    // The last step: exactly onto the goal (the next step stops there).
    return { x: goal, v: nv };
  }
  // The step passes the goal. A slow view lands on it (the next step stops there).
  // A fast view (the goal came toward it faster than it can brake) passes and
  // comes back eased: no sudden stop.
  if (dir !== 0 && Math.sign(goal - nx) === -dir && Math.abs(nv) <= slow) {
    nx = goal;
  }
  return { x: nx, v: nv };
}

export class SideScroll {
  constructor(settings = SCROLL_SETTINGS) {
    this.s = settings;
    this.x = 0;
    this.y = 0;
    this.vx = 0;
    this.vy = 0;
    /** The view window size (m). */
    this.viewW = 2.4;
    this.viewH = 1.5;
    /** The limits of the offset (m). */
    this.minX = 0;
    this.maxX = 0;
    this.minY = 0;
    this.maxY = 0;
    /** "follow": the view follows Boop. "manual": the view goes to the player's goal and stays there. */
    this.mode = "follow";
    this.goalX = 0;
    this.goalY = 0;
    /** Largest speed seen (for tests and the view hook). */
    this.peakSpeed = 0;
  }

  /**
   * The view window and the live room. The view window sits on the room floor and is
   * centred on x = 0 at offset 0.
   * @param {number} viewW
   * @param {number} viewH
   * @param {number[]} roomMin live room box min (x, y, z)
   * @param {number[]} roomMax live room box max
   */
  setLimits(viewW, viewH, roomMin, roomMax) {
    this.viewW = Math.max(0.1, viewW);
    this.viewH = Math.max(0.1, viewH);
    const halfSpare = Math.max(0, (roomMax[0] - roomMin[0] - this.viewW) * 0.5);
    const cx = (roomMin[0] + roomMax[0]) * 0.5;
    this.minX = cx - halfSpare;
    this.maxX = cx + halfSpare;
    this.minY = 0;
    this.maxY = Math.max(0, roomMax[1] - roomMin[1] - this.viewH);
    this.goalX = clamp(this.goalX, this.minX, this.maxX);
    this.goalY = clamp(this.goalY, this.minY, this.maxY);
  }

  /** True if the room is larger than the view on some axis. */
  get active() {
    return this.maxX - this.minX > 1e-4 || this.maxY - this.minY > 1e-4;
  }

  /** True while the view is still at rest inside its limits. */
  get atRest() {
    return Math.abs(this.vx) < 1e-6 && Math.abs(this.vy) < 1e-6;
  }

  /** Follow Boop again (eased, from where the view is now). */
  follow() {
    this.mode = "follow";
  }

  /** A goal set by the player (wheel, keys, hall map): the view eases there and stays. */
  scrollTo(x, y = this.goalY) {
    if (this.mode !== "manual") {
      this.goalX = this.x;
      this.goalY = this.y;
    }
    this.mode = "manual";
    this.goalX = clamp(x, this.minX, this.maxX);
    this.goalY = clamp(y, this.minY, this.maxY);
  }

  /** Move the goal by (dx, dy) from the current goal (or from the view, after a follow). */
  scrollBy(dx, dy = 0) {
    const bx = this.mode === "manual" ? this.goalX : this.x;
    const by = this.mode === "manual" ? this.goalY : this.y;
    this.scrollTo(bx + dx, by + dy);
  }

  /** A hand drag: the view moves with the hand at once, inside the limits. */
  dragBy(dx, dy = 0) {
    this.mode = "manual";
    this.x = clamp(this.x + dx, this.minX, this.maxX);
    this.y = clamp(this.y + dy, this.minY, this.maxY);
    this.goalX = this.x;
    this.goalY = this.y;
    this.vx = 0;
    this.vy = 0;
  }

  /**
   * The follow goal for Boop's centre (bx, by): the view moves only when Boop
   * leaves the dead zone, and then just enough to keep him on its edge.
   */
  followGoal(bx, by) {
    const cx = this.x;
    const cy = this.y + this.viewH * 0.5;
    const dzx = this.viewW * this.s.deadZoneX;
    const dzy = this.viewH * this.s.deadZoneY;
    let gx = this.x;
    let gy = this.y;
    if (bx > cx + dzx) gx = bx - dzx;
    else if (bx < cx - dzx) gx = bx + dzx;
    if (by > cy + dzy) gy = by - dzy - this.viewH * 0.5;
    else if (by < cy - dzy) gy = by + dzy - this.viewH * 0.5;
    return [clamp(gx, this.minX, this.maxX), clamp(gy, this.minY, this.maxY)];
  }

  /**
   * Advance the view by dt seconds.
   * @param {number} dt
   * @param {null | number[]} boop Boop's centre (x, y), or null
   * @param {boolean} [followAllowed=true] false while the player builds
   * @returns {{x:number, y:number}}
   */
  step(dt, boop, followAllowed = true) {
    let gx;
    let gy;
    let vMax;
    let aMax;
    if (this.mode === "follow" && followAllowed && boop) {
      [gx, gy] = this.followGoal(boop[0], boop[1]);
      vMax = this.s.followSpeedViews * this.viewW;
      aMax = this.s.followAccelViews * this.viewW;
    } else if (this.mode === "manual") {
      gx = this.goalX;
      gy = this.goalY;
      vMax = this.s.manualSpeedViews * this.viewW;
      aMax = this.s.manualAccelViews * this.viewW;
    } else {
      // No goal: stay, but ease back inside the limits (after the room got smaller).
      gx = clamp(this.x, this.minX, this.maxX);
      gy = clamp(this.y, this.minY, this.maxY);
      vMax = this.s.followSpeedViews * this.viewW;
      aMax = this.s.followAccelViews * this.viewW;
    }
    const ax = easeAxis(this.x, this.vx, gx, dt, vMax, aMax);
    const ay = easeAxis(this.y, this.vy, gy, dt, vMax, aMax);
    this.x = ax.x;
    this.vx = ax.v;
    this.y = ay.x;
    this.vy = ay.v;
    const sp = Math.hypot(this.vx, this.vy);
    if (sp > this.peakSpeed) this.peakSpeed = sp;
    return { x: this.x, y: this.y };
  }

  /** Back to the start view at once (a new session or a test). */
  reset() {
    this.x = 0;
    this.y = 0;
    this.vx = 0;
    this.vy = 0;
    this.goalX = 0;
    this.goalY = 0;
    this.mode = "follow";
    this.peakSpeed = 0;
  }
}
