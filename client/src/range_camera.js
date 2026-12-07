/**
 * Cameras of the Range (docs/GAME.md "The Range", docs/worklog/opus-range.md).
 *
 * Pure logic with no three.js and no DOM, so node tests can run it
 * (tests/e2e/test_range_camera.mjs).
 *
 * SideScrollCamera (the Range default):
 * - In the room the view stays still. From the launch on, Boop stays at a
 *   fixed place across the screen (SIDE.aimFrac of the width from the left)
 *   and the world scrolls past. At the launch Boop's place glides from where
 *   it was to that place over SIDE.easeS (0.35 s).
 * - For height the camera moves back along its own view direction (a dolly:
 *   the same look as a zoom, with a constant lens). It keeps the floor at the
 *   same height on the screen and Boop under SIDE.topFrac of the height, so
 *   Boop and the ground are both in view. Out fast, back in slowly.
 * - The orientation and the lens never change: no roll, no pitch, no FOV
 *   change, no shake. "Again" is a cut back to the room view.
 *   (The first rule, |a| <= 6 m/s2, let Boop fly off the screen after a fast
 *   launch. The orchestrator replaced it on 2026-12-07: Boop must always be
 *   on the screen.)
 *
 * ChaseCamera ("Behind Boop" and "Boop's eyes", experimental, off by default):
 * - The up vector is always the world up, so the horizon is level.
 * - The view direction turns at most MAX_TURN_DEG_S (90 deg/s) and its pitch
 *   stays within +-PITCH_MAX_DEG.
 * - "Boop's eyes: raw" follows the head with its roll and no turn limit.
 *   It is a separate option with its own warning.
 */

export const SIDE = Object.freeze({
  aimFrac: 0.35, // Boop sits at this part of the view width from the left during a run
  easeS: 0.35, // s: the scroll eases in over this time after the run starts
  topFrac: 0.72, // Boop's centre stays under this part of the view height (from the bottom)
  hardTopFrac: 0.9, // never above this (the zoom catches up at once)
  headroomM: 0.3, // m above Boop's centre (its size and a margin)
  zoomOutOmega: 5.0, // rad/s, zoom out (critically damped)
  zoomInOmega: 1.0, // rad/s, zoom back in (slower, calm)
  zoomMax: 60,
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

function smoothstep(t) {
  const u = clamp(t, 0, 1);
  return u * u * (3 - 2 * u);
}

export class SideScrollCamera {
  constructor(opts = {}) {
    this.p = { ...SIDE, ...opts };
    this.viewW = 3;
    this.viewH = 2;
    this.active = false;
    this.t = 0;
    this.x = 0;
    this.y = 0;
    this.zoom = 1;
    this.zoomV = 0;
    this.vx = 0;
  }

  /**
   * Back to the room view in one cut.
   * @param {number} viewW  width of the room view at Boop's depth (m)
   * @param {number} viewH  height of the room view at Boop's depth (m)
   */
  reset(viewW, viewH) {
    this.setView(viewW, viewH);
    this.active = false;
    this.t = 0;
    this.x = 0;
    this.y = 0;
    this.zoom = 1;
    this.zoomV = 0;
    this.vx = 0;
    this.u0 = null;
  }

  setView(viewW, viewH) {
    this.viewW = Math.max(0.5, viewW);
    this.viewH = Math.max(0.5, viewH);
  }

  /**
   * @param {number} dt  s
   * @param {{dx: number, h: number, floorV: number, floorOffset: number, run: boolean}} b
   *   dx = Boop x minus the x of the room view centre (m), h = Boop's height
   *   above the floor (m), floorV = the floor's place in the room view (part of
   *   the height from the bottom), floorOffset = height of the room view centre
   *   above the floor (m), run = a run is on.
   * @returns {{x: number, y: number, zoom: number}} the camera offset from the
   *   room view (m) and the dolly factor (1 = the room view; 2 = twice as far)
   */
  update(dt, b) {
    const p = this.p;
    if (!(dt > 0)) return { x: this.x, y: this.y, zoom: this.zoom };
    dt = Math.min(dt, 0.05);
    if (b.run) this.active = true;
    if (!this.active) return { x: this.x, y: this.y, zoom: this.zoom };
    this.t += dt;

    // Zoom: Boop under topFrac of the height, with the floor where it is in the room view
    const span = Math.max(0.05, p.topFrac - b.floorV) * this.viewH;
    const want = clamp((Math.max(0, b.h) + p.headroomM) / span, 1, p.zoomMax);
    const om = want > this.zoom ? p.zoomOutOmega : p.zoomInOmega;
    this.zoomV += (om * om * (want - this.zoom) - 2 * om * this.zoomV) * dt;
    this.zoom += this.zoomV * dt;
    const hardSpan = Math.max(0.05, p.hardTopFrac - b.floorV) * this.viewH;
    const need = clamp((Math.max(0, b.h) + p.headroomM * 0.5) / hardSpan, 1, p.zoomMax);
    if (this.zoom < need) {
      this.zoom = need;
      this.zoomV = Math.max(0, this.zoomV);
    }
    this.zoom = clamp(this.zoom, 1, p.zoomMax);

    // Track: Boop's place across the screen glides from where it was at the launch to aimFrac
    // (smoothstep over easeS). The camera holds Boop from the first frame: a launch takes Boop to
    // full speed at once, so a camera that eased its own speed in would lose it.
    if (this.u0 == null) this.u0 = clamp(0.5 + b.dx / (this.viewW * this.zoom), 0.05, 0.95);
    const e = smoothstep(this.t / p.easeS);
    const u = this.u0 + (p.aimFrac - this.u0) * e;
    const x = b.dx + (0.5 - u) * this.viewW * this.zoom;
    this.vx = (x - this.x) / dt;
    this.x = x;
    // The floor keeps its place on the screen while the camera moves back
    this.y = b.floorOffset * (this.zoom - 1);
    return { x: this.x, y: this.y, zoom: this.zoom };
  }

  get state() {
    return { x: this.x, y: this.y, zoom: this.zoom, vx: this.vx, t: this.t };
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
