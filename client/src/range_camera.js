/**
 * Cameras of the Range (docs/GAME.md "The Range", docs/worklog/opus-range.md).
 *
 * Pure logic with no three.js and no DOM, so node tests can run it
 * (tests/e2e/test_range_camera.mjs).
 *
 * SideScrollCamera (the Range default):
 * - The camera keeps the orientation and the lens of the room view. It only
 *   moves along x (track) and y (pedestal). Roll, pitch and FOV never change.
 * - Each axis is a critically damped follow with a dead zone and a look-ahead.
 *   The acceleration and the jerk have hard limits (ease in and ease out):
 *   |a| <= 6 m/s2 and |j| <= 30 m/s3 for the vector of the two axes.
 * - During a run the track only goes forward, so the x speed never changes
 *   sign. "Again" is a cut back to the room view (no motion).
 * - For height the camera uses a slow pedestal, not a zoom: a zoom changes the
 *   size of Boop and of the ground (motion in depth), and that causes more
 *   motion sickness than a slow vertical slide. The FOV stays constant.
 *
 * ChaseCamera ("Behind Boop" and "Boop's eyes", experimental, off by default):
 * - The up vector is always the world up, so the horizon is level.
 * - The view direction turns at most MAX_TURN_DEG_S (90 deg/s) and its pitch
 *   stays within +-PITCH_MAX_DEG.
 * - "Boop's eyes: raw" follows the head with its roll and no turn limit.
 *   It is a separate option with its own warning.
 */

export const SIDE = Object.freeze({
  aMax: 6.0, // m/s2, vector limit of the camera acceleration
  jMax: 30.0, // m/s3, vector limit of the camera jerk
  // Share of the limits for each axis: sqrt(ax^2 + ay^2) <= aMax, same for jerk
  axShare: 0.86,
  ayShare: 0.5,
  omega: 2.2, // rad/s, follow rate (critically damped)
  deadZoneFrac: 0.08, // of the view width: no motion while Boop is this near its aim point
  aimFrac: 0.38, // Boop sits at this part of the view width from the left during a run
  lookAheadS: 0.25, // s of travel added to the aim point
  lookAheadFrac: 0.12, // most look-ahead, as a part of the view width
  vMax: 80.0, // m/s, most track speed
  // Pedestal: the camera rises only when Boop is above this part of the view height
  riseFrac: 0.68,
  // and comes down to the room height when Boop is below this part
  fallFrac: 0.3,
  yOmega: 1.2, // rad/s, slower than the track
  feedForward: 0.9, // part of Boop's x speed that the track takes over
  velGain: 4.0, // 1/s, speed follow (the limits shape the ease in and out)
  brakeShare: 0.6, // braking curve uses this part of aMax (margin for the jerk limit)
  overshootM: 0.3, // m past the aim point the camera may coast before it stops
});

export const CHASE = Object.freeze({
  maxTurnDegS: 90.0,
  pitchMaxDeg: 25.0,
  behindDist: 1.6, // m behind Boop
  behindHeight: 0.55, // m above Boop
  lookAhead: 1.0, // m ahead of Boop
  posOmega: 5.0, // rad/s, position follow (critically damped)
  headingMinSpeed: 1.0, // m/s: below this the heading holds
  eyesAhead: 0.12, // m in front of the head
});

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

/**
 * One axis with a jerk limit and an acceleration limit. `aDes` is the wanted
 * acceleration; the axis moves its acceleration toward it by at most jMax*dt.
 * With `forwardOnly`, the speed never goes below 0: the acceleration may not be
 * more negative than -sqrt(2*jMax*v) (it can still come back to 0 before v is 0).
 */
class LimitedAxis {
  constructor(aMax, jMax, forwardOnly) {
    this.aMax = aMax;
    this.jMax = jMax;
    this.forwardOnly = forwardOnly;
    this.x = 0;
    this.v = 0;
    this.a = 0;
  }

  reset(x) {
    this.x = x;
    this.v = 0;
    this.a = 0;
  }

  step(dt, aDes) {
    let want = clamp(aDes, -this.aMax, this.aMax);
    if (this.forwardOnly) {
      const v = Math.max(0, this.v);
      // The jerk-limited stop: from (v, a<0) the speed reaches 0 with a = 0 if a >= -sqrt(2 j v).
      // A little margin (0.8) keeps the discrete steps inside the limit.
      const aFloor = -Math.sqrt(2 * this.jMax * 0.8 * v);
      if (want < aFloor) want = aFloor;
    }
    const da = clamp(want - this.a, -this.jMax * dt, this.jMax * dt);
    this.a += da;
    this.v += this.a * dt;
    if (this.forwardOnly && this.v < 0) {
      this.v = 0;
      if (this.a < 0) this.a = Math.min(0, this.a + this.jMax * dt);
    }
    this.x += this.v * dt;
  }
}

/** Critically damped wanted acceleration toward `target` (with speed `v`). */
function springAcc(x, v, target, omega) {
  return omega * omega * (target - x) - 2 * omega * v;
}

export class SideScrollCamera {
  constructor(opts = {}) {
    this.p = { ...SIDE, ...opts };
    const p = this.p;
    this.track = new LimitedAxis(p.aMax * p.axShare, p.jMax * p.axShare, true);
    this.ped = new LimitedAxis(p.aMax * p.ayShare, p.jMax * p.ayShare, false);
    this.viewW = 3;
    this.viewH = 2;
    this.baseY = 0;
    this.trackTarget = 0;
    this.pedTarget = 0;
    this.active = false;
  }

  /**
   * Back to the room view in one cut.
   * @param {number} viewW  width of the view at Boop's depth (m)
   * @param {number} viewH  height of the view at Boop's depth (m)
   */
  reset(viewW, viewH) {
    this.viewW = Math.max(0.5, viewW);
    this.viewH = Math.max(0.5, viewH);
    this.track.reset(0);
    this.ped.reset(0);
    this.trackTarget = 0;
    this.pedTarget = 0;
    this.active = false;
  }

  setView(viewW, viewH) {
    this.viewW = Math.max(0.5, viewW);
    this.viewH = Math.max(0.5, viewH);
  }

  /**
   * @param {number} dt  s
   * @param {{dx: number, dy: number, vx: number, run: boolean}} b
   *   Boop relative to the room view: dx = Boop x minus the x of the view
   *   centre in the room view, dy = Boop height above the view centre in the
   *   room view, vx = Boop x speed, run = a run is on (the camera may follow).
   * @returns {{x: number, y: number}} the camera offset from the room view (m)
   */
  update(dt, b) {
    const p = this.p;
    if (!(dt > 0)) return { x: this.track.x, y: this.ped.x };
    dt = Math.min(dt, 0.05);
    const w = this.viewW;
    const h = this.viewH;
    if (b.run) this.active = true;
    if (!this.active) {
      // In the room the view stays still
      this.track.step(dt, -2 * p.omega * this.track.v);
      this.ped.step(dt, -2 * p.omega * this.ped.v);
      return { x: this.track.x, y: this.ped.x };
    }

    // Track: aim so Boop sits at aimFrac of the width, plus a look-ahead, with a dead zone.
    const look = clamp(p.lookAheadS * Math.max(0, b.vx), 0, p.lookAheadFrac * w);
    const aimOffset = (0.5 - p.aimFrac) * w; // Boop left of centre
    const want = b.dx + aimOffset + look;
    if (want - this.trackTarget > p.deadZoneFrac * w) this.trackTarget = want - p.deadZoneFrac * w;
    else if (want - this.trackTarget < -p.deadZoneFrac * w) this.trackTarget = want + p.deadZoneFrac * w;
    const err = this.trackTarget - this.track.x;
    // Wanted speed: Boop's speed plus the error, never faster than the camera can stop
    // before the aim point (braking curve with the jerk margin): no overshoot, no backward move.
    const aB = this.track.aMax * p.brakeShare;
    const room = Math.max(0, err + p.overshootM);
    const vBrake = Math.sqrt(2 * aB * room);
    const vWant = clamp(Math.max(0, b.vx) * p.feedForward + p.omega * err, 0, Math.min(vBrake, p.vMax));
    this.track.step(dt, (vWant - this.track.v) * p.velGain);

    // Pedestal: rise when Boop is high in the view, come back down when low.
    const yInView = b.dy - this.ped.x; // Boop height above the current view centre
    const top = (p.riseFrac - 0.5) * h;
    const low = (p.fallFrac - 0.5) * h;
    if (yInView > top) this.pedTarget = b.dy - top;
    else if (yInView < low) this.pedTarget = Math.max(0, b.dy - low);
    this.pedTarget = Math.max(0, this.pedTarget);
    const eY = this.pedTarget - this.ped.x;
    const aBy = this.ped.aMax * p.brakeShare;
    const vYmax = Math.sqrt(2 * aBy * Math.abs(eY));
    const vYwant = clamp(p.yOmega * eY, -vYmax, vYmax);
    this.ped.step(dt, (vYwant - this.ped.v) * p.velGain);
    return { x: this.track.x, y: this.ped.x };
  }

  get state() {
    return {
      x: this.track.x,
      y: this.ped.x,
      vx: this.track.v,
      vy: this.ped.v,
      ax: this.track.a,
      ay: this.ped.a,
    };
  }
}

// ---- Chase cameras --------------------------------------------------------

function norm3(v) {
  const l = Math.hypot(v[0], v[1], v[2]);
  return l > 1e-9 ? [v[0] / l, v[1] / l, v[2] / l] : [1, 0, 0];
}

/** Turn unit vector `cur` toward unit vector `want` by at most `maxRad`. */
export function turnToward(cur, want, maxRad) {
  const dot = clamp(cur[0] * want[0] + cur[1] * want[1] + cur[2] * want[2], -1, 1);
  const ang = Math.acos(dot);
  if (ang <= maxRad || ang < 1e-9) return [want[0], want[1], want[2]];
  // Spherical interpolation by t = maxRad / ang
  const t = maxRad / ang;
  const s = Math.sin(ang);
  if (s < 1e-6) {
    // opposite: turn about the world up
    const c = Math.cos(maxRad);
    const sn = Math.sin(maxRad);
    return norm3([cur[0] * c - cur[2] * sn, cur[1], cur[0] * sn + cur[2] * c]);
  }
  const k0 = Math.sin((1 - t) * ang) / s;
  const k1 = Math.sin(t * ang) / s;
  return norm3([cur[0] * k0 + want[0] * k1, cur[1] * k0 + want[1] * k1, cur[2] * k0 + want[2] * k1]);
}

function limitPitch(dir, maxDeg) {
  const h = Math.hypot(dir[0], dir[2]);
  const pitch = Math.atan2(dir[1], h);
  const lim = (maxDeg * Math.PI) / 180;
  if (Math.abs(pitch) <= lim) return dir;
  const p = clamp(pitch, -lim, lim);
  const hx = h > 1e-9 ? dir[0] / h : 1;
  const hz = h > 1e-9 ? dir[2] / h : 0;
  return [hx * Math.cos(p), Math.sin(p), hz * Math.cos(p)];
}

export class ChaseCamera {
  constructor(opts = {}) {
    this.p = { ...CHASE, ...opts };
    this.heading = [1, 0, 0]; // horizontal travel direction
    this.dir = [1, 0, 0]; // view direction (unit)
    this.pos = [0, 0, 0];
    this.vel = [0, 0, 0];
    this.ready = false;
  }

  reset() {
    this.ready = false;
  }

  /**
   * @param {number} dt
   * @param {"behind" | "eyes" | "eyes_raw"} mode
   * @param {{com: number[], vel: number[], head: number[], headFwd: number[], headUp?: number[]}} b
   * @returns {{pos: number[], dir: number[], up: number[]}}
   */
  update(dt, mode, b) {
    const p = this.p;
    dt = Math.min(Math.max(dt, 0), 0.05);
    const hs = Math.hypot(b.vel[0], b.vel[2]);
    if (hs > p.headingMinSpeed) {
      this.heading = norm3([b.vel[0], 0, b.vel[2]]);
    } else if (!this.ready && b.headFwd) {
      const f = norm3([b.headFwd[0], 0, b.headFwd[2]]);
      if (Math.hypot(f[0], f[2]) > 0.5) this.heading = f;
    }
    let wantPos;
    let wantDir;
    if (mode === "behind") {
      wantPos = [
        b.com[0] - this.heading[0] * p.behindDist,
        b.com[1] + p.behindHeight,
        b.com[2] - this.heading[2] * p.behindDist,
      ];
      const look = [
        b.com[0] + this.heading[0] * p.lookAhead,
        b.com[1] + 0.1,
        b.com[2] + this.heading[2] * p.lookAhead,
      ];
      wantDir = norm3([look[0] - wantPos[0], look[1] - wantPos[1], look[2] - wantPos[2]]);
    } else {
      // Boop's eyes. Stabilised: the travel direction (or the head's own heading at rest), level.
      const speed = Math.hypot(b.vel[0], b.vel[1], b.vel[2]);
      if (mode === "eyes_raw" && b.headFwd) {
        wantDir = norm3(b.headFwd);
      } else if (speed > p.headingMinSpeed) {
        wantDir = norm3(b.vel);
      } else {
        wantDir = this.ready ? this.dir : this.heading;
      }
      wantPos = [
        b.head[0] + wantDir[0] * p.eyesAhead,
        b.head[1] + wantDir[1] * p.eyesAhead,
        b.head[2] + wantDir[2] * p.eyesAhead,
      ];
    }
    if (mode !== "eyes_raw") wantDir = limitPitch(wantDir, p.pitchMaxDeg);

    if (!this.ready) {
      this.pos = wantPos.slice();
      this.vel = [0, 0, 0];
      this.dir = wantDir.slice();
      this.ready = true;
    } else {
      if (mode === "eyes_raw") {
        this.dir = wantDir;
        this.pos = wantPos.slice();
      } else {
        const maxRad = ((p.maxTurnDegS * Math.PI) / 180) * dt;
        this.dir = limitPitch(turnToward(this.dir, wantDir, maxRad), p.pitchMaxDeg);
        if (mode === "eyes") {
          this.pos = wantPos.slice();
        } else {
          const w = p.posOmega;
          for (let i = 0; i < 3; i++) {
            const acc = w * w * (wantPos[i] - this.pos[i]) - 2 * w * this.vel[i];
            this.vel[i] += acc * dt;
            this.pos[i] += this.vel[i] * dt;
          }
        }
      }
    }
    const up = mode === "eyes_raw" && b.headUp ? norm3(b.headUp) : [0, 1, 0];
    return { pos: this.pos, dir: this.dir, up };
  }
}

/** The order of the view button: in the Range "side", in the sandbox "room". */
export function nextView(cur, inRange) {
  const order = inRange ? ["side", "behind", "eyes"] : ["room", "behind", "eyes"];
  const i = order.indexOf(cur);
  return order[(i + 1) % order.length];
}

export const VIEW_LABELS = Object.freeze({
  side: "Side view",
  room: "Room view",
  behind: "Behind Boop",
  eyes: "Boop's eyes",
});
