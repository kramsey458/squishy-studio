/**
 * Still-camera room fit (pure math: no DOM, no WebGL; Node tests import it).
 *
 * The owner's rule (docs/FEEL.md section 6.1): the view does not move during
 * play. So the default pose must show every place that Boop can reach. This
 * module computes that pose from the room box that the server sends (HELLO
 * room min/max), the viewport size and the "safe area": the part of the
 * screen that no HUD element covers.
 *
 * Method. The view direction is fixed (yaw 0, a small pitch down) and so is
 * the vertical field of view. The principal point (the image of the view
 * axis) goes to the centre of the safe area through a lens shift (three.js
 * `setViewOffset`). Then every constraint "corner k projects inside the safe
 * area, with a margin" is linear in the camera position. The camera height and
 * distance come from a small linear program: move the camera as far forward as
 * the constraints allow, so Boop is as large as the fit permits.
 *
 * Coordinates: y up, the camera looks toward -z (the open front of the room is
 * the +z side). Screen pixels: x to the right, y down, origin at the top left.
 */

export const FIT_SETTINGS = Object.freeze({
  /** Vertical field of view of the fitted camera, degrees. */
  fovDeg: 22,
  /** Pitch of the view axis below the horizon, degrees (shows the floor). */
  pitchDeg: 7,
  /** Free pixels between a projected room corner and the safe-area edge. */
  marginPx: 8,
  /** Gate D: Boop's standing height on screen, as a fraction of the viewport height. */
  minBoopFrac: 0.18,
  /** Boop's standing height (m) when the asset does not tell (assets/boop: 0.40 m). */
  boopHeight: 0.4,
  /** Smallest depth of a room corner in front of the camera (m). */
  minDepth: 0.25,
});

/**
 * The 8 corners of the box [min, max].
 * @param {number[]} min
 * @param {number[]} max
 * @returns {number[][]}
 */
export function boxCorners(min, max) {
  const out = [];
  for (let i = 0; i < 8; i++) {
    out.push([i & 1 ? max[0] : min[0], i & 2 ? max[1] : min[1], i & 4 ? max[2] : min[2]]);
  }
  return out;
}

/**
 * Camera basis for yaw 0 and a pitch down of `pitchRad`.
 * r: screen right, u: screen up, d: view direction (into the screen).
 */
export function cameraBasis(pitchRad) {
  const s = Math.sin(pitchRad);
  const c = Math.cos(pitchRad);
  return { r: [1, 0, 0], u: [0, c, -s], d: [0, -s, -c] };
}

/** Focal length in CSS pixels for a vertical field of view over `heightPx`. */
export function focalPx(fovDeg, heightPx) {
  return (heightPx * 0.5) / Math.tan((fovDeg * Math.PI) / 360);
}

/**
 * Project a world point with the fitted-camera model (same mapping as three.js
 * PerspectiveCamera + lookAt + setViewOffset; tests/e2e/test_camera_fit.mjs
 * checks the two against each other).
 * @returns {{x: number, y: number, depth: number}}
 */
export function projectPoint(p, fit) {
  const { r, u, d } = cameraBasis((fit.pitchDeg * Math.PI) / 180);
  const q0 = p[0] - fit.pos[0];
  const q1 = p[1] - fit.pos[1];
  const q2 = p[2] - fit.pos[2];
  const xc = q0 * r[0] + q1 * r[1] + q2 * r[2];
  const yc = q0 * u[0] + q1 * u[1] + q2 * u[2];
  const w = q0 * d[0] + q1 * d[1] + q2 * d[2];
  const f = focalPx(fit.fovDeg, fit.height);
  return { x: fit.principal[0] + (f * xc) / w, y: fit.principal[1] - (f * yc) / w, depth: w };
}

/**
 * Normalise a safe area against the viewport. Returns null if it is empty.
 * @param {{left:number, top:number, right:number, bottom:number}} safe
 */
export function clampSafeArea(safe, width, height) {
  const left = Math.max(0, Math.min(width, safe.left));
  const right = Math.max(0, Math.min(width, safe.right));
  const top = Math.max(0, Math.min(height, safe.top));
  const bottom = Math.max(0, Math.min(height, safe.bottom));
  if (right - left < 4 || bottom - top < 4) return null;
  return { left, top, right, bottom };
}

/**
 * Fit the still camera to the room.
 *
 * @param {object} o
 * @param {number[]} o.roomMin  HELLO room.min (m)
 * @param {number[]} o.roomMax  HELLO room.max (m)
 * @param {number} o.width      viewport width (CSS px)
 * @param {number} o.height     viewport height (CSS px)
 * @param {{left:number, top:number, right:number, bottom:number}} o.safe  safe area (CSS px)
 * @param {number} [o.fovDeg]
 * @param {number} [o.pitchDeg]
 * @param {number} [o.marginPx]
 * @param {number} [o.boopHeight]  Boop's standing height (m)
 * @param {number[]} [o.boopFoot]   where Boop stands (default: centre of the floor)
 * @returns {null | {
 *   pos: number[], target: number[], fovDeg: number, pitchDeg: number,
 *   width: number, height: number, safe: object, principal: number[],
 *   viewOffset: number[], radius: number, near: number, far: number,
 *   corners: {x:number, y:number, depth:number}[], minMarginPx: number,
 *   boopHeightPx: number, boopFrac: number, binding: string,
 *   boopFracBound: number, meetsBoopFrac: boolean
 * }}
 */
export function computeCameraFit(o) {
  const width = Math.max(1, o.width);
  const height = Math.max(1, o.height);
  const safe = clampSafeArea(o.safe || { left: 0, top: 0, right: width, bottom: height }, width, height);
  if (!safe) return null;
  const fovDeg = o.fovDeg ?? FIT_SETTINGS.fovDeg;
  const pitchDeg = o.pitchDeg ?? FIT_SETTINGS.pitchDeg;
  const margin = o.marginPx ?? FIT_SETTINGS.marginPx;
  const boopHeight = o.boopHeight > 0 ? o.boopHeight : FIT_SETTINGS.boopHeight;
  const roomMin = o.roomMin;
  const roomMax = o.roomMax;

  const L = safe.left + margin;
  const R = safe.right - margin;
  const T = safe.top + margin;
  const B = safe.bottom - margin;
  if (R - L < 2 || B - T < 2) return null;
  const px = (safe.left + safe.right) * 0.5;
  const py = (safe.top + safe.bottom) * 0.5;
  const f = focalPx(fovDeg, height);
  const pitch = (pitchDeg * Math.PI) / 180;
  const sp = Math.sin(pitch);
  const cp = Math.cos(pitch);

  // By symmetry the camera sits on the room's centre line (x). The unknowns are
  // the camera height Cy and distance Cz. Each constraint: k0 + ky*Cy + kz*Cz <= 0.
  const cx = (roomMin[0] + roomMax[0]) * 0.5;
  const cons = [];
  const kR = R - px;
  const kL = L - px;
  const kT = py - T;
  const kB = py - B;
  for (const P of boxCorners(roomMin, roomMax)) {
    const xc = P[0] - cx;
    // depth w = w0 + sp*Cy + cp*Cz ; screen-up yc = y0 - cp*Cy + sp*Cz
    const w0 = -sp * P[1] - cp * P[2];
    const y0 = cp * P[1] - sp * P[2];
    const wy = sp;
    const wz = cp;
    const yy = -cp;
    const yz = sp;
    cons.push([f * xc - kR * w0, -kR * wy, -kR * wz]); // right edge
    cons.push([kL * w0 - f * xc, kL * wy, kL * wz]); // left edge
    cons.push([f * y0 - kT * w0, f * yy - kT * wy, f * yz - kT * wz]); // top edge
    cons.push([kB * w0 - f * y0, kB * wy - f * yy, kB * wz - f * yz]); // bottom edge
    cons.push([FIT_SETTINGS.minDepth - w0, -wy, -wz]); // in front of the camera
  }

  // Maximise d.C = -sp*Cy - cp*Cz (the camera as close as the fit allows).
  // The feasible vertices of the 2D linear program are pairwise intersections.
  const vertices = [];
  let bestObj = -Infinity;
  const tol = 1e-7;
  for (let i = 0; i < cons.length; i++) {
    for (let j = i + 1; j < cons.length; j++) {
      const a = cons[i];
      const b = cons[j];
      const det = a[1] * b[2] - a[2] * b[1];
      if (Math.abs(det) < 1e-12) continue;
      const cy = (-a[0] * b[2] + a[2] * b[0]) / det;
      const cz = (-a[1] * b[0] + a[0] * b[1]) / det;
      if (!Number.isFinite(cy) || !Number.isFinite(cz)) continue;
      let ok = true;
      for (let k = 0; k < cons.length; k++) {
        const c = cons[k];
        const v = c[0] + c[1] * cy + c[2] * cz;
        if (v > tol * (1 + Math.abs(c[0]))) {
          ok = false;
          break;
        }
      }
      if (!ok) continue;
      const obj = -sp * cy - cp * cz;
      vertices.push([cy, cz, obj]);
      if (obj > bestObj) bestObj = obj;
    }
  }
  if (!vertices.length) return null;
  // If one pair of edges binds (for example the width on a portrait phone), the
  // best poses form a segment along the camera's up axis: take its middle, so
  // the room sits in the centre of the free space instead of against one edge.
  let lo = null;
  let hi = null;
  for (const v of vertices) {
    if (v[2] < bestObj - 1e-9 * (1 + Math.abs(bestObj))) continue;
    const along = cp * v[0] - sp * v[1];
    if (!lo || along < lo[0]) lo = [along, v];
    if (!hi || along > hi[0]) hi = [along, v];
  }
  const best = [(lo[1][0] + hi[1][0]) * 0.5, (lo[1][1] + hi[1][1]) * 0.5];

  const pos = [cx, best[0], best[1]];
  const center = [
    cx,
    (roomMin[1] + roomMax[1]) * 0.5,
    (roomMin[2] + roomMax[2]) * 0.5,
  ];
  const dirs = cameraBasis(pitch);
  const dCenter =
    (center[0] - pos[0]) * dirs.d[0] + (center[1] - pos[1]) * dirs.d[1] + (center[2] - pos[2]) * dirs.d[2];
  const target = [pos[0] + dirs.d[0] * dCenter, pos[1] + dirs.d[1] * dCenter, pos[2] + dirs.d[2] * dCenter];

  const fit = {
    pos,
    target,
    fovDeg,
    pitchDeg,
    width,
    height,
    safe,
    marginPx: margin,
    principal: [px, py],
    // three.js setViewOffset(1, 1, ox, oy, 1, 1): shifts the principal point to (px, py).
    viewOffset: [(width * 0.5 - px) / width, (height * 0.5 - py) / height],
    radius: dCenter,
    near: 0.03,
    far: 0,
    corners: [],
    minMarginPx: Infinity,
    boopHeightPx: 0,
    boopFrac: 0,
    binding: "",
    boopFracBound: 0,
    meetsBoopFrac: false,
  };

  let farthest = 0;
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const P of boxCorners(roomMin, roomMax)) {
    const s = projectPoint(P, fit);
    fit.corners.push(s);
    farthest = Math.max(farthest, s.depth);
    minX = Math.min(minX, s.x);
    maxX = Math.max(maxX, s.x);
    minY = Math.min(minY, s.y);
    maxY = Math.max(maxY, s.y);
    fit.minMarginPx = Math.min(
      fit.minMarginPx,
      s.x - safe.left,
      safe.right - s.x,
      s.y - safe.top,
      safe.bottom - s.y
    );
  }
  fit.far = Math.max(20, farthest * 3 + 4);
  // Which pair of safe-area edges holds the fit (the slack in the other is larger).
  const slackX = R - L - (maxX - minX);
  const slackY = B - T - (maxY - minY);
  fit.binding = slackX < slackY ? "width" : "height";

  const foot = o.boopFoot || [cx, roomMin[1], center[2]];
  const top = projectPoint([foot[0], foot[1] + boopHeight, foot[2]], fit);
  const bottom = projectPoint(foot, fit);
  fit.boopHeightPx = Math.abs(bottom.y - top.y);
  fit.boopFrac = fit.boopHeightPx / height;
  fit.meetsBoopFrac = fit.boopFrac >= FIT_SETTINGS.minBoopFrac;
  // Upper bound for any view that keeps the whole room in the safe area
  // (orthographic limit, Boop upright on screen): Boop / room extent on the binding axis.
  const roomW = roomMax[0] - roomMin[0];
  const roomH = roomMax[1] - roomMin[1];
  const boundH = ((B - T) * boopHeight) / roomH / height;
  const boundW = ((R - L) * boopHeight) / roomW / height;
  fit.boopFracBound = Math.min(boundH, boundW);
  return fit;
}

/**
 * The room rule (the room follows the screen). The page picks the room once,
 * before the session starts, from the free space of the screen; the room is
 * then fixed for the session (a rotation or a resize only refits the camera).
 * Limits: width 1.3 to 2.4 m, height 1.5 to 2.6 m, steps of 0.1 m, depth 1.6 m
 * (server/protocol.py room_box checks the same limits).
 */
export const ROOM_RULE = Object.freeze({
  widthRange: Object.freeze([1.3, 2.4]),
  heightRange: Object.freeze([1.5, 2.6]),
  depth: 1.6,
  step: 0.1,
  /** The room of a landscape screen: the protocol default room. */
  defaultWidth: 2.4,
  defaultHeight: 1.5,
  /** Rooms with Boop within this fraction of the largest Boop count as equal; the larger room wins. */
  tieFrac: 0.01,
});

/** Room box {min, max} of a room of this width and height (centred on x = z = 0, floor at y = 0). */
export function roomBox(width, height, depth = ROOM_RULE.depth) {
  const r4 = (v) => Math.round(v * 1e4) / 1e4 + 0; // + 0 turns -0 into 0
  return {
    min: [r4(-width / 2), 0, r4(-depth / 2)],
    max: [r4(width / 2), r4(height), r4(depth / 2)],
  };
}

function stepsOf([lo, hi], step) {
  const out = [];
  const n = Math.round((hi - lo) / step);
  for (let i = 0; i <= n; i++) out.push(Math.round((lo + i * step) * 1e4) / 1e4);
  return out;
}

/**
 * Pick the room for a screen.
 *
 * Landscape (width >= height): the room of today (2.4 x 1.5 m).
 * Portrait: of all rooms on the 0.1 m grid inside the limits, take the ones
 * whose fitted still view shows Boop within 1 % of the largest; of those, the
 * room with the largest front area (width x height), then the larger width.
 *
 * @param {object} o  viewport `width`, `height` (CSS px) and `safe` area, as for computeCameraFit
 *                    (fovDeg, pitchDeg, marginPx and boopHeight pass through).
 * @returns {null | {width:number, height:number, min:number[], max:number[], rule:string,
 *   boopFrac:number, fit:object, best:{width:number, height:number, boopFrac:number}}}
 */
export function pickRoom(o) {
  const fitFor = (w, h) => {
    const box = roomBox(w, h);
    return computeCameraFit({ ...o, roomMin: box.min, roomMax: box.max });
  };
  const result = (w, h, rule, fit, best) => {
    const box = roomBox(w, h);
    return { width: w, height: h, min: box.min, max: box.max, rule, boopFrac: fit.boopFrac, fit, best };
  };
  const landscape = o.width >= o.height;
  if (landscape) {
    const fit = fitFor(ROOM_RULE.defaultWidth, ROOM_RULE.defaultHeight);
    if (!fit) return null;
    const best = { width: ROOM_RULE.defaultWidth, height: ROOM_RULE.defaultHeight, boopFrac: fit.boopFrac };
    return result(ROOM_RULE.defaultWidth, ROOM_RULE.defaultHeight, "landscape", fit, best);
  }
  const rows = [];
  let best = null;
  for (const w of stepsOf(ROOM_RULE.widthRange, ROOM_RULE.step)) {
    for (const h of stepsOf(ROOM_RULE.heightRange, ROOM_RULE.step)) {
      const fit = fitFor(w, h);
      if (!fit) continue;
      rows.push({ w, h, fit });
      if (!best || fit.boopFrac > best.fit.boopFrac) best = { w, h, fit };
    }
  }
  if (!best) return null;
  const floor = best.fit.boopFrac * (1 - ROOM_RULE.tieFrac);
  let pick = null;
  for (const r of rows) {
    if (r.fit.boopFrac < floor) continue;
    if (!pick || r.w * r.h > pick.w * pick.h + 1e-9 || (Math.abs(r.w * r.h - pick.w * pick.h) <= 1e-9 && r.w > pick.w)) {
      pick = r;
    }
  }
  return result(pick.w, pick.h, "portrait", pick.fit, { width: best.w, height: best.h, boopFrac: best.fit.boopFrac });
}
