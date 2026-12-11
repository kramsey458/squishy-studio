/**
 * The Far Field's logic on the page (docs/RANGE.md "The Far Field"). No three.js here: tests run
 * it in Node (tests/e2e/test_range_far.mjs).
 *
 * - ``makeFarLayout``: where each band, chimney, catcher and landmark is, from the server's own
 *   data (HELLO.range.far, server/range_far.py). The page keeps no copy of a number.
 * - ``FarCam``: the Far Field's camera. Boop keeps his place on the page, and the frame grows
 *   smoothly with his speed and his height. It never shakes and never rolls.
 * - ``StretchSpring`` and ``stretchMatrix``: the drawn stretch of his body at speed and at a catch,
 *   with a wobble that lasts after a landing.
 * - ``heroSize`` and ``PuffSpring``: his drawn size in flight, and the puff of TENSE.
 * - ``fmtDistance``: the read-out's text, from metres to kilometres.
 */

/** The camera's numbers (design values). */
export const FAR_CAM = Object.freeze({
  perMps: 1 / 45, // the frame grows by its own size for each 45 m/s
  perM: 1 / 70, // and for each 70 m of height
  kMax: 8, // the largest frame: 8 times the play view (his picture keeps its size on the page: HERO)
  zoomOmega: 1.5, // 1/s: the zoom's spring (critically damped: no overshoot)
  placeOmega: 2.4, // 1/s: his place on the page
  leadFrac: 0.14, // he flies this share of the width behind the centre: more view ahead
  leadFullMps: 12, // the lead is full from this speed
  underFrac: 0.18, // high up he is this share of the height over the centre: more view below
  floorFrac: 0.17, // near the ground the floor is this share of the height over the bottom
  softFrac: 0.06, // the blend between "on the floor frame" and "with him" (share of the height)
  restFrac: 0.12, // at rest he is this share of the height under the centre
  // At rest after a run the frame eases in to this share of the play view (about 8 m on his
  // track): the view rests on him and on what he wrecked there, his body larger on the page
  restK: 0.35,
  restFloorFrac: 0.2, // at rest the floor is this share of the height over the bottom
  restWreckM: 14, // a break this near him at rest: the frame holds him and it
  restRoomM: 6, // with this much room round the two
});

/** The stretch's numbers (design values). */
export const STRETCH = Object.freeze({
  omega: 15, // rad/s: the wobble's pitch
  zeta: 0.2, // its damping: about 4 swings that you can see
  min: 0.62,
  max: 3.2,
  landKick: 0.085, // each m/s of a touchdown's fall pushes the stretch down this much per second
  landKickMax: 7.5,
});

import { clipBands, makeZoneLayout } from "./range_zones.js";

function num(v, d = 0) {
  const n = Number(v);
  return Number.isFinite(n) ? n : d;
}

/**
 * The Far Field's layout from HELLO.range.far. All distances are metres from the launcher.
 * Returns null when the server sent none.
 */
export function makeFarLayout(far) {
  if (!far || !Array.isArray(far.bands) || !(num(far.lap0_m) > 0)) return null;
  const fromM = num(far.from_m, 120);
  const lap0 = num(far.lap0_m, 400);
  const grow = Math.max(1.01, num(far.lap_grow, 2));
  const bands = far.bands.map(([kind, a, b]) => ({ kind: String(kind), a: num(a), b: num(b) }));
  const ch = far.chimney || {};
  const ct = far.catch || {};
  const catchers = (far.catchers || []).map(([s, k]) => [num(s), num(k)]);
  const landmarks = (far.landmarks || []).map(([d, kind]) => ({ d: num(d), kind: String(kind) }));
  const gale = far.gale || {};
  const hill = far.hill || {};
  const rail = far.rail || {};
  const zl = makeZoneLayout(far.zones); // the places along the track (range_zones.js): their own ground

  function lapSpan(n) {
    let start = fromM;
    let len = lap0;
    for (let i = 0; i < n; i++) {
      start += len;
      len *= grow;
    }
    return [start, len];
  }
  function lapOf(d) {
    if (!(d >= fromM)) return -1;
    let start = fromM;
    let len = lap0;
    let n = 0;
    while (d >= start + len && n < 60) {
      start += len;
      len *= grow;
      n += 1;
    }
    return n;
  }
  /** The laps that touch [a, b]. */
  function lapsBetween(a, b) {
    const out = [];
    if (b < fromM) return out;
    const n0 = Math.max(0, lapOf(Math.max(a, fromM)));
    for (let n = n0; n < n0 + 64; n++) {
      const [start, len] = lapSpan(n);
      if (start > b) break;
      out.push([n, start, len]);
    }
    return out;
  }
  function bandsBetween(a, b) {
    const out = [];
    for (const [n, start, len] of lapsBetween(a, b)) {
      for (const band of bands) {
        const x0 = start + band.a * len;
        const x1 = start + band.b * len;
        if (x1 >= a && x0 <= b) out.push({ kind: band.kind, x0, x1, lap: n });
      }
    }
    return zl ? clipBands(out, zl.zones, a, b) : out;
  }
  function bandAt(d) {
    const zq = zl?.zoneAt(d);
    if (zq?.ground) return zq.ground;
    const n = lapOf(d);
    if (n < 0) return "yard";
    const [start, len] = lapSpan(n);
    const s = (d - start) / len;
    for (const band of bands) if (s >= band.a && s < band.b) return band.kind;
    return "turf";
  }
  function chimneysBetween(a, b) {
    const out = [];
    const w = num(ch.width_m, 52);
    for (const [n, start, len] of lapsBetween(a - w, b)) {
      const x0 = start + num(ch.share, 0.19) * len;
      if (x0 + w >= a && x0 <= b) out.push({ lap: n, x0, x1: x0 + w, top: num(ch.top_m, 220) });
    }
    return out;
  }
  // The Band Crew's level (server/range_far.py CREW_AT_KM): each level strings one more lap of
  // catchers and makes the far bands fling harder (from lap crew_gain_from_lap on: the first laps
  // are the same at each level). The snapshot's extension gives it (setCrew).
  let crew = 0;
  const crewTop = Array.isArray(ct.crew_at_km) ? ct.crew_at_km.length : 0;
  function setCrew(n) {
    crew = Math.max(0, Math.min(crewTop, Math.round(num(n, 0))));
  }
  function catcher(n, idx) {
    const [start, len] = lapSpan(n);
    const row = catchers[idx];
    if (!row || n >= num(ct.laps, 5) + crew) return null; // only the first laps have catchers
    const hard = n >= num(ct.crew_gain_from_lap, 0) ? crew : 0;
    const y = num(ct.h0, 6) * Math.pow(num(ct.h_grow, 1.9), n) * row[1];
    return {
      lap: n,
      idx,
      x: start + row[0] * len,
      y,
      r: y * num(ct.r_share, 0.62), // a tall band: its opening is a share of its height
      dv: num(ct.dv0, 26) * Math.pow(num(ct.dv_grow, 1.7), n) * (1 + num(ct.crew_dv_gain, 0) * hard),
      crew,
      hard, // the crew's level on a band that flings harder with it (0 on a near band)
    };
  }
  function catchersBetween(a, b) {
    const out = [];
    for (const [n] of lapsBetween(a, b)) {
      for (let i = 0; i < catchers.length; i++) {
        const c = catcher(n, i);
        if (c && c.x + c.r >= a && c.x - c.r <= b) out.push(c);
      }
    }
    return out;
  }
  function landmarksBetween(a, b) {
    return landmarks.filter((m) => m.d >= a && m.d <= b);
  }
  /** The top of the jelly over the floor at ``d`` inside the hills band [x0, x1] (server hill_height). */
  function hillHeight(d, x0, x1) {
    if (!(d > x0 && d < x1)) return 0;
    const edge = Math.min(d - x0, x1 - d);
    const ramp = Math.min(1, edge / 6);
    const wave = 0.72 + 0.28 * Math.cos((2 * Math.PI * (d - x0)) / num(hill.wave, 26));
    return num(hill.height, 7) * ramp * wave;
  }
  /** The ground's height over the floor at ``d``: the top of a hill, and 0 on each other band. */
  function groundUp(d) {
    if (zl?.zoneAt(d)?.ground) return 0;
    const n = lapOf(d);
    if (n < 0) return 0;
    const [start, len] = lapSpan(n);
    const sh = (d - start) / len;
    for (const band of bands) {
      if (sh >= band.a && sh < band.b) return band.kind === "hills" ? hillHeight(d, start + band.a * len, start + band.b * len) : 0;
    }
    return 0;
  }
  /** The gale's speed along the field at a height and a distance (m/s). */
  function galeAt(h, d = 1e9) {
    const ramp = Math.min(1, Math.max(0, (d - fromM) / Math.max(1, num(gale.ramp_m, 60))));
    const floor = num(gale.floor_m, 60);
    const knee = num(gale.knee_m, floor);
    const low = num(gale.low_per_m, num(gale.per_m, 0.7)) * Math.min(Math.max(0, h - floor), Math.max(0, knee - floor));
    return ramp * (low + num(gale.per_m, 0.7) * Math.max(0, h - knee));
  }
  return {
    fromM,
    lapSpan,
    lapOf,
    bandAt,
    bandsBetween,
    chimneysBetween,
    catcher,
    catchersBetween,
    setCrew,
    landmarks,
    landmarksBetween,
    hillHeight,
    groundUp,
    galeAt,
    galeFloor: num(gale.floor_m, 60),
    cloudDecks: (far.cloud_decks || []).map((v) => num(v)),
    thickAir: num(far.air?.thick_m, 400),
    pondSink: num(far.pond?.sink, 0.22),
    chimneyWidth: num(ch.width_m, 52),
    catchAngle: (num(ct.angle_deg, 27) * Math.PI) / 180,
    catchPullS: num(ct.pull_s, 0.42),
    railLen: (rail.len_m || [0]).map((v) => num(v)),
    railGain: (rail.gain || [1]).map((v) => num(v, 1)),
    railNames: (rail.names || [""]).map(String),
    zones: zl,
  };
}

/** The next landmark past ``d`` (or null), and the last one behind it. */
export function landmarkNear(layout, d) {
  let next = null;
  let last = null;
  for (const m of layout?.landmarks || []) {
    if (m.d > d) {
      if (!next) next = m;
    } else last = m;
  }
  return { next, last };
}

/** The read-out's text: whole metres under 1 km, then kilometres with three figures. */
export function fmtDistance(m) {
  // Whole metres first, and each step with whole numbers. So a distance and its rounded value
  // give the same text (the read-out has the fraction, the run's card has whole metres), and no
  // binary fraction decides a digit (6885 m is "6.89 km", not the "6.88" of (6.885).toFixed(2))
  const v = Math.round(Math.max(0, num(m)));
  if (v < 1000) return `${v} m`;
  const c = Math.round(v / 10); // hundredths of a kilometre
  if (c < 1000) return `${Math.floor(c / 100)}.${String(c % 100).padStart(2, "0")} km`;
  const d = Math.round(v / 100); // tenths
  if (d < 1000) return `${Math.floor(d / 10)}.${d % 10} km`;
  return `${Math.round(v / 1000).toLocaleString("en-US")} km`;
}

/** One step of a critically damped spring. Returns [x, v]. */
function damped(x, v, target, omega, dt) {
  const d = x - target;
  const e = Math.exp(-omega * dt);
  const k = v + omega * d;
  return [target + (d + k * dt) * e, (v - omega * k * dt) * e];
}

/** A smooth maximum of ``a`` and ``b`` (``soft`` m wide). */
export function smoothMax(a, b, soft) {
  if (!(soft > 1e-9)) return Math.max(a, b);
  const d = (a - b) / soft;
  if (d > 30) return a;
  if (d < -30) return b;
  return b + soft * Math.log1p(Math.exp(d));
}

/**
 * The Far Field's camera. Boop keeps his place on the page (his drawn place plus a slow offset),
 * so a speed of 200 m/s shows on the world and not as a jitter of his body. The frame's size is
 * the play view's times ``k``: 1 at rest, larger with his speed and his height. Each value moves
 * on a critically damped spring: no overshoot, no shake, no roll.
 */
export class FarCam {
  constructor() {
    this.reset();
  }

  reset() {
    this.on = false;
    this.k = 1;
    this.kv = 0;
    this.offX = 0;
    this.offXv = 0;
    this.offY = 0;
    this.offYv = 0;
  }

  /** Start from the frame that the page shows now: no cut. */
  start(frame, home, x, y) {
    this.on = true;
    this.k = Math.max(FAR_CAM.restK, frame.w / Math.max(1e-6, home.w));
    this.kv = 0;
    this.offX = frame.cx - x;
    this.offXv = 0;
    this.offY = frame.cy - y;
    this.offYv = 0;
  }

  /**
   * One frame. ``home``: the play view ({w, h, topM}); ``floorY``: the ground; ``b``: Boop's drawn
   * centre and speed ({x, y, vx, vy}); ``rest``: the run is over and he lies still.
   * Returns the frame {cx, cy, w, h, topM, k}.
   */
  step(dt, home, floorY, b, rest = false, wreckX = null) {
    const C = FAR_CAM;
    const sp = Math.hypot(b.vx, b.vy);
    const height = Math.max(0, b.y - floorY);
    // At rest with a break near him (``wreckX``, within restWreckM): the frame holds both
    const wx = rest && Number.isFinite(wreckX) && Math.abs(wreckX - b.x) < C.restWreckM ? wreckX : null;
    const kRest = wx == null ? C.restK : Math.max(C.restK, (Math.abs(wx - b.x) + C.restRoomM) / Math.max(1e-6, home.w));
    const kT = rest ? kRest : Math.min(C.kMax, 1 + sp * C.perMps + height * C.perM);
    const h = Math.max(1e-4, Math.min(0.1, dt));
    [this.k, this.kv] = damped(this.k, this.kv, kT, C.zoomOmega, h);
    this.k = Math.max(C.restK, Math.min(C.kMax * 1.02, this.k));
    const w = home.w * this.k;
    const fh = home.h * this.k;
    const lead = rest ? (wx == null ? 0 : 0.5 * (wx - b.x)) : C.leadFrac * w * Math.min(1, Math.abs(b.vx) / C.leadFullMps) * (b.vx < 0 ? -1 : 1);
    [this.offX, this.offXv] = damped(this.offX, this.offXv, lead, C.placeOmega, h);
    const offYT = rest ? C.restFrac * fh : -C.underFrac * fh;
    [this.offY, this.offYv] = damped(this.offY, this.offYv, offYT, C.placeOmega, h);
    // Near the ground the frame stands on the floor. Higher, it goes with him
    // (at rest a little higher: the wreck round him shows over the tray)
    const floorCy = floorY + (0.5 - (rest ? C.restFloorFrac : C.floorFrac)) * fh;
    const cy = smoothMax(b.y + this.offY, floorCy, C.softFrac * fh);
    return { cx: b.x + this.offX, cy, w, h: fh, topM: (Number(home.topM) || 0) * this.k, k: this.k };
  }
}

/**
 * The drawn stretch of his body: it follows the server's value (the speed, the catch) on a spring
 * that swings, so a change rings on for about a second. A touchdown kicks it down: a squash, then
 * the wobble.
 */
export class StretchSpring {
  constructor() {
    this.s = 1;
    this.v = 0;
  }

  reset() {
    this.s = 1;
    this.v = 0;
  }

  /** A touchdown with a fall of ``vyIn`` m/s (positive). */
  land(vyIn) {
    this.v -= Math.min(STRETCH.landKickMax, STRETCH.landKick * Math.max(0, num(vyIn)) * STRETCH.omega);
  }

  step(target, dt) {
    const T = STRETCH;
    let left = Math.max(0, Math.min(0.1, num(dt)));
    const tgt = Math.max(T.min, Math.min(T.max, num(target, 1)));
    while (left > 1e-9) {
      const h = Math.min(left, 1 / 240);
      const a = -T.omega * T.omega * (this.s - tgt) - 2 * T.zeta * T.omega * this.v;
      this.v += a * h;
      this.s += this.v * h;
      left -= h;
    }
    if (this.s < T.min) {
      this.s = T.min;
      this.v = Math.max(0, this.v);
    } else if (this.s > T.max) {
      this.s = T.max;
      this.v = Math.min(0, this.v);
    }
    return this.s;
  }
}

/**
 * His drawn size in flight (design values). The distance comes from his soft body, so his body
 * must show at each moment that counts: the stretch at a catch, a skim, a bounce. The frame grows
 * to 8 times the play view, and a true-size Boop is then 10 px long on a page of 1920 px. So his
 * picture keeps its size on the page: ``nearShare`` of the page's width (170 px of 1920) in each
 * frame up to ``nearK`` times the play view, and a little less up to the widest frame (``farShare``,
 * 125 px: height makes him a little smaller). At rest in the play view (k = 1) he has his true
 * size, and the growth comes in up to ``fromK`` (a speed of 9 m/s). Only his picture grows. The solver's body, each
 * contact and each measure stay true. The view does not move for it: no push-in, no shake.
 * ``pivotM``: near the ground the growth is about a point this far under his centre, or about the
 * ground when he is nearer to it, so a grown Boop stands on the ground and not in it. From
 * ``liftFullM`` to ``liftTopM`` over the ground the point comes up to his centre, and on a rail
 * it is his centre: his picture is then at his true place (on the rail's line, in a band).
 * ``bodyM``: his length.
 */
export const HERO = Object.freeze({ fromK: 1.2, nearShare: 170 / 1920, farShare: 125 / 1920, nearK: 4.5, tauS: 0.25, pivotM: 0.6, liftFullM: 2, liftTopM: 14, railTauS: 0.2, bodyM: 0.4 });

/**
 * How far under his centre the point of the growth is, for a height over the ground (m). His
 * drawn height grows with his true height for each drawn size up to 14.
 */
export function heroLift(heightM) {
  const h = Math.max(0, num(heightM));
  const fade = Math.min(1, Math.max(0, (HERO.liftTopM - h) / (HERO.liftTopM - HERO.liftFullM)));
  return Math.min(h, HERO.pivotM) * fade;
}

/**
 * The drawn size (1 or more) for a frame ``k`` times a play view that is ``homeW`` m wide.
 * It grows with ``k`` without a step, so his size on the page never falls while the frame grows.
 */
export function heroSize(k, homeW = 10) {
  const kk = Math.max(1, num(k, 1));
  const u = Math.min(1, Math.max(0, (kk - HERO.nearK) / Math.max(1e-6, FAR_CAM.kMax - HERO.nearK)));
  const share = HERO.nearShare + (HERO.farShare - HERO.nearShare) * u;
  const full = Math.max(1, (share * Math.max(1, num(homeW, 10)) * kk) / HERO.bodyM);
  const t = Math.min(1, (kk - 1) / (HERO.fromK - 1));
  return 1 + (full - 1) * t * t * (3 - 2 * t);
}

/**
 * TENSE on his body (design values): he puffs up. His picture grows by ``gain`` on a spring that
 * swings one time, so the press shows as a pop at any size of the view, with no text.
 */
export const PUFF = Object.freeze({ gain: 0.14, omega: 26, zeta: 0.42 });

/** The puff's spring: it follows the server's TENSE value (0 to 1). ``step`` returns the size factor. */
export class PuffSpring {
  constructor() {
    this.reset();
  }

  reset() {
    this.x = 0;
    this.v = 0;
  }

  step(tense, dt) {
    const tgt = Math.min(1, Math.max(0, num(tense)));
    let left = Math.max(0, Math.min(0.1, num(dt)));
    while (left > 1e-9) {
      const h = Math.min(left, 1 / 240);
      this.v += (-PUFF.omega * PUFF.omega * (this.x - tgt) - 2 * PUFF.zeta * PUFF.omega * this.v) * h;
      this.x += this.v * h;
      left -= h;
    }
    this.x = Math.min(1.6, Math.max(-0.4, this.x));
    return 1 + PUFF.gain * this.x;
  }
}

/**
 * The body's render matrix (column-major, 16 numbers): a stretch by ``s`` along the unit direction
 * (dx, dy) about his centre ``c`` (the solver's frame), a squeeze across it that keeps his volume,
 * the drawn size ``g`` about the point ``lift`` under his centre, and then the move to his true
 * place (the Far Field's origin ``ox``, ``oy``).
 */
export function stretchMatrix(ox, oy, c, dx, dy, s, g = 1, lift = 0) {
  const k = Math.max(0.2, num(s, 1));
  const q = 1 / Math.sqrt(k); // across: the volume stays
  const n = Math.hypot(dx, dy);
  const ux = n > 1e-6 ? dx / n : 1;
  const uy = n > 1e-6 ? dy / n : 0;
  // A = q I + (k - q) u u^T in the plane, q across the page
  const a = q + (k - q) * ux * ux;
  const b = (k - q) * ux * uy;
  const d = q + (k - q) * uy * uy;
  const cx = num(c?.[0]);
  const cy = num(c?.[1]);
  const cz = num(c?.[2]);
  // v -> p + G (c + A (v - c) - p), with the point p = c - (0, lift, 0)
  const G = Math.max(0.2, num(g, 1));
  const py = cy - Math.max(0, num(lift));
  const tx = cx + G * (cx - (a * cx + b * cy) - cx) + num(ox);
  const ty = py + G * (cy - (b * cx + d * cy) - py) + num(oy);
  const tz = cz - G * q * cz;
  return [G * a, G * b, 0, 0, G * b, G * d, 0, 0, 0, 0, G * q, 0, tx, ty, tz, 1];
}
