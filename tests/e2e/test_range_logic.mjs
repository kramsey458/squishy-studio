// The Range's page logic (client/src/range_logic.js) with no WebGL: frames, camera, aim, card.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

import {
  BEATS,
  CANNON,
  CANNON_RIG,
  GOAL_SIGN,
  LAYERS,
  REST_DEG,
  SEAT,
  SLING_FORK,
  SLING_POUCH,
  BoopTrack,
  ScrollCamera,
  ScrollTarget,
  TRACK,
  applyMatrix,
  bandCurvePoints,
  bodyMatrix,
  cameraDistance,
  cannonLift,
  cannonLowest,
  cannonRigFrame,
  farFor,
  groundUnder,
  goalSign,
  layerHalfWidth,
  layerSlots,
  pouchInnerU,
  pouchParamsAt,
  pullSquash,
  rangeLoopLevels,
  recoilAt,
  restAngleFor,
  seatPose,
  slingRigFrame,
  slotHash,
  wallBoxes,
  whipAt,
  DEBRIS,
  FOLLOW,
  RANGE_SOUND,
  RangeContactGate,
  INTRO,
  LAUNCHER_BACK_M,
  LAUNCHER_FRAC,
  PLAN,
  PlanView,
  frameAt,
  pressAims,
  AIM,
  AIM_ARROW,
  aimArc,
  aimArrow,
  arrowShape,
  aimFromDrag,
  dragFullPx,
  floorFrameCy,
  homeFrame,
  planWMax,
  boopMarkAlpha,
  BOOP_MARK,
  seatUp,
  START,
  startZoom,
  firstGoalBox,
  LAUNCHER_SEAT_M,
  buyLine,
  causeLine,
  debrisChunks,
  cardModel,
  ghostKind,
  introAt,
  partCentroids,
  parseSurfPart,
  sparks,
  stageFrames,
  startsPerSecond,
  stepDamped,
  warmth,
  LONG,
  RestSettle,
  clamp,
  quinticTo,
  isLongRow,
  longFlightHome,
  longFrames,
  shortFrames,
  courseZoom,
  cardKeys,
  payWord,
  resumeLevel,
} from "../../client/src/range_logic.js";
import { fieldBar } from "../../client/src/range_flight_ui.js";
import { LookPan, PAN_TAB, planEdges } from "../../client/src/range_pan.js";
import { GAUGE, aimNumbers, dangerAt, fillColour, gaugeGeom, gaugeRadius, ghostPull, zoneAt } from "../../client/src/range_gauge.js";

const S1 = {
  key: "s1",
  name: "Cardboard Door",
  size: [12, 5.5],
  launch: [0, 0],
  pieces: [
    { id: 1, key: "door", kind: "barrier", pos: [8, 3], angle: Math.PI / 2, length: 6, r: 0.12, goal: true },
    { id: 2, key: "foam", kind: "foam", pos: [12.6, 3], angle: Math.PI / 2, length: 6, r: 0.2, goal: false },
  ],
};
const S6 = { key: "s6", size: [36, 9], launch: [0, 4], pieces: [] };

const VIEW = [10, 5.625]; // server/range_levels.py VIEW_M
const TOP = 0.14; // the page's top band: 100 px of 720

test("the launcher view is 10 m wide at 16:9 with the launcher at its place and Boop's seat 42 percent up", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  assert.equal(f.launcher.w, 10);
  assert.ok(Math.abs(f.launcher.h - 5.625) < 1e-9);
  // Boop (0.39 m) stands about 75 px tall at 1920x1080 (the owner: "camera needs zooming out")
  const px = (0.39 / f.launcher.h) * 1080;
  assert.ok(px > 70 && px < 80, px);
  // Stage 1's door (8 m out, 0.24 m thick) shows at one notch of the wheel wider, 0.2 m or more
  // inside the edge (the play view shows 7 m ahead: the launcher stands further in for the pull's room)
  const one = homeFrame(f, f.launcher.w * PLAN.wheelStep);
  assert.ok(one.cx + one.w / 2 >= 3.2 + 8.0 + 0.12 + 0.2, "the door in view one notch wider");
  const left = f.launcher.cx - f.launcher.w / 2;
  const back = 3.2 - left;
  assert.ok(back >= LAUNCHER_FRAC * f.launcher.w - 1e-9 && back >= LAUNCHER_BACK_M - 1e-9);
  assert.ok(Math.abs(back - Math.max(LAUNCHER_FRAC * f.launcher.w, LAUNCHER_BACK_M)) < 1e-9);
  // Boop's seat (LAUNCHER_SEAT_M over the launch point, on the floor here) seatUp of the height over
  // the bottom: a full pull straight down (37 percent of the height at 16:9) and 5 percent under it
  assert.ok(Math.abs(seatUp(16 / 9) - 0.42) < 1e-9);
  assert.ok(Math.abs(LAUNCHER_SEAT_M - (f.launcher.cy - f.launcher.h / 2) - seatUp(16 / 9) * f.launcher.h) < 1e-9);
  assert.ok(Math.abs(seatUp(1500 / 1190) - (0.37 * (9 / 16) * (1500 / 1190) + 0.05)) < 1e-9, "a narrow page: its own pull");
  assert.deepEqual(f.anchor, [3.2, LAUNCHER_SEAT_M], "the zoom scales round Boop's seat");
  assert.equal(f.launcher.floorCy, f.launcher.cy, "the release does not move the view up or down");
  assert.ok(Math.abs(floorFrameCy(f.box, f.launcher.h) - f.launcher.cy) < 0.01 * f.launcher.h, "FOLLOW.floorFrac: the play view's at 16:9");
  assert.ok(Math.abs(f.launcher.topM - TOP * f.launcher.h) < 1e-9);
  // The overview holds the whole rig under the top band
  assert.ok(f.overview.cx - f.overview.w / 2 <= f.box.x0 && f.overview.cx + f.overview.w / 2 >= f.box.x1);
  assert.ok(f.overview.cy + f.overview.h / 2 - f.overview.topM >= f.box.y1 - 1e-9);
});

test("the cannon's breech shows: the launcher view keeps LAUNCHER_BACK_M on its left also on a narrow window", () => {
  const f = stageFrames(S6, 3.2, 0, VIEW, 4 / 3, TOP);
  assert.ok(3.2 - (f.launcher.cx - f.launcher.w / 2) >= LAUNCHER_BACK_M - 1e-9);
  // Boop standing at -0.80 m before his hop (0.15 m round), and the cannon's breech at its lowest aim
  // with its recoil: all inside the left edge
  const left = f.launcher.cx - f.launcher.w / 2;
  assert.ok(3.2 - 0.8 - 0.15 > left);
  const C = SEAT.cannon;
  for (let deg = -30; deg <= 45; deg += 5) {
    const a = (deg * Math.PI) / 180;
    const breech = C.pivot[0] - (C.back_m + CANNON.recoilM) * Math.cos(a) - C.radius_m * Math.abs(Math.sin(a));
    assert.ok(3.2 + breech > left, `${deg} deg`);
  }
  // The sling's pouch at a full pull of its best band
  assert.ok(3.2 - 0.65 - 0.15 > left);
});

test("a high launch ledge lifts the launcher view so the launcher shows under the top band", () => {
  const f = stageFrames(S6, 3.2, 0, VIEW, 16 / 9, TOP);
  assert.ok(f.launcher.cy + f.launcher.h / 2 - f.launcher.topM >= 4 + 1.2 - 1e-9);
});

test("the follow is critically damped: no overshoot, and it settles", () => {
  let x = 0;
  let v = 0;
  let peak = 0;
  for (let i = 0; i < 600; i++) {
    [x, v] = stepDamped(x, v, 10, FOLLOW.omegaX, 1 / 60);
    peak = Math.max(peak, x);
  }
  assert.ok(peak <= 10 + 1e-9);
  assert.ok(Math.abs(x - 10) < 1e-3);
});

/**
 * A flight from the launch point (x0, y0) at v0 m/s and ``deg``: a push over the stroke, then a
 * ballistic arc with floor bounces (the floor at y = 0.2 for his centre), optional ``wallX`` (a dead
 * stop there), stepped at 60 Hz with the page's flow (the smoothed speed for the target, the raw
 * speed for the keep). Returns per frame: Boop's place, the camera's frame and acceleration.
 */
function fly(f, v0, deg, { wallX = Infinity, frames = 420, x0 = 3.2, y0 = 0.56 } = {}) {
  const cam = new ScrollCamera();
  cam.cut(f.launcher);
  const tgt = new ScrollTarget();
  // The page knows its walls: a dead stop at wallX is a wall whose face is his radius further on
  const walls = Number.isFinite(wallX) ? [{ x0: wallX + FOLLOW.braceR, x1: wallX + 0.6, y0: 0, y1: 9 }] : [];
  const a = (deg * Math.PI) / 180;
  const ux = Math.cos(a);
  const uy = Math.sin(a);
  const L = 0.3;
  const a0 = (v0 * v0) / L;
  let x = x0;
  let y = y0;
  let vx = 0;
  let vy = 0;
  let s = 0;
  let pv = [x, y];
  const velS = [0, 0];
  tgt.reset([x, y]);
  const dt = 1 / 60;
  const out = [];
  for (let i = 0; i < frames; i++) {
    for (let k = 0; k < 10; k++) {
      const h = dt / 10;
      if (s < L) {
        const sp = Math.hypot(vx, vy) + a0 * (1 - s / L) * h;
        vx = ux * sp;
        vy = uy * sp;
        s += sp * h;
      } else vy -= 9.81 * h;
      x += vx * h;
      y += vy * h;
      if (y < 0.2 && vy < 0) {
        y = 0.2;
        vy = -0.35 * vy;
        vx *= 0.97;
      }
      if (x > wallX) {
        x = wallX;
        vx = 0;
      }
    }
    const ka = 1 - Math.exp(-dt / 0.06);
    const raw = i === 0 ? [0, 0] : [(x - pv[0]) / dt, (y - pv[1]) / dt];
    if (i > 0) {
      velS[0] += (raw[0] - velS[0]) * ka;
      velS[1] += (raw[1] - velS[1]) * ka;
    }
    pv = [x, y];
    const T = tgt.update([x, y], velS, dt, f.launcher, f.box, walls);
    cam.step(T, dt, { x, y, vx: raw[0], vy: raw[1], ay: y > 0.25 ? -9.81 : 0, floorY: 0.15, minCy: f.launcher.floorCy });
    out.push({ x, y, cx: cam.cx, cy: cam.cy, w: cam.w, h: cam.h, topM: cam.topM, ax: cam.ax, ay: cam.ay, vx: cam.vx, vy: cam.vy });
  }
  return out;
}

/**
 * Shakes: a back-and-forth of the view (its velocity on ``key`` turns round twice within ``win`` s,
 * and the view moves ``amp`` m or more between the turns; speeds under ``min`` m/s do not count).
 * One turn (a lob's rise and fall, a settle after a stop) is a move, not a shake; a turn of a few
 * millimetres does not show.
 */
function shakes(rows, key, min = 0.05, win = 0.4, amp = 0.02) {
  const pk = key === "vx" ? "cx" : "cy";
  let n = 0;
  let sign = 0;
  let lastFlip = null; // {t, p}
  for (let i = 0; i < rows.length; i++) {
    const v = rows[i][key];
    if (Math.abs(v) < min) continue;
    const sg = Math.sign(v);
    if (sign !== 0 && sg !== sign) {
      const t = i / 60;
      const p = rows[i - 1][pk]; // the turning point: the last place before the turn
      if (lastFlip && t - lastFlip.t < win && Math.abs(p - lastFlip.p) >= amp) n++;
      lastFlip = { t, p };
    }
    sign = sg;
  }
  return n;
}

const WIDE = { key: "w", size: [300, 6], launch: [0, 0], pieces: [] };

test("the scroll camera never zooms or rolls: a flight moves only the centre", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  for (const r of fly(f, 26, 30)) {
    assert.equal(r.w, f.launcher.w);
    assert.equal(r.h, f.launcher.h);
  }
  // The camera has no roll or zoom state at all: its frame is a centre and a fixed size
  assert.deepEqual(Object.keys(new ScrollCamera().frame).sort(), ["cx", "cy", "h", "topM", "w"]);
});

test("the scroll camera keeps Boop in the frame on the worst flights, with a bounded acceleration and no shake", () => {
  const cases = [
    [34, 0],
    [34, 10],
    [34, 45],
    [34, -30],
    [26, 85],
    [26, 60],
    [22, 45],
    [18, 30],
    [12, 20],
  ];
  for (const asp of [16 / 9, 4 / 3, 2000 / 994]) {
    const f = stageFrames(WIDE, 3.2, 0, VIEW, asp, TOP);
    for (const [v0, deg] of cases) {
      for (const wallX of [Infinity, 3.2 + 14]) {
        const rows = fly(f, v0, deg, { wallX });
        let peak = 0;
        for (const r of rows) {
          const tag = `${asp.toFixed(2)} ${v0} m/s ${deg} deg wall ${wallX}`;
          assert.ok(Math.abs(r.x - r.cx) <= 0.5 * r.w - 0.2, `${tag}: x out of the frame`);
          assert.ok(r.y - r.cy <= 0.5 * r.h - r.topM - 0.1, `${tag}: under the top band`);
          assert.ok(r.y - r.cy >= -0.5 * r.h + 0.1, `${tag}: over the bottom`);
          assert.ok(r.cy >= f.launcher.floorCy - 0.2, `${tag}: a dip under the floor frame`);
          peak = Math.max(peak, Math.hypot(r.ax, r.ay));
        }
        assert.ok(peak <= FOLLOW.accelMax + 1e-6, `${v0} ${deg}: ${peak}`);
        assert.equal(shakes(rows, "vx"), 0, `${v0} m/s ${deg} deg: a shake in x`);
        assert.equal(shakes(rows, "vy"), 0, `${v0} m/s ${deg} deg: a shake in y`);
      }
    }
  }
});

test("the camera's acceleration changes smoothly: no step (bounded jerk)", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const rows = fly(f, 34, 10, { wallX: 3.2 + 14 });
  // A step of the command reaches the acceleration through the lag FOLLOW.accelTauS
  const jerkMax = (2 * FOLLOW.accelMax) / FOLLOW.accelTauS;
  for (let i = 1; i < rows.length; i++) {
    const j = Math.hypot(rows[i].ax - rows[i - 1].ax, rows[i].ay - rows[i - 1].ay) * 60;
    assert.ok(j <= jerkMax, `${i}: ${j}`);
  }
});

test("real flights from the server (walls, rebounds, knock-outs): Boop stays in the frame, no shake", () => {
  // tests/e2e/fixtures/range_flights.json (tests/server/record_range_flights.py): Boop's centre at 60 Hz
  const data = JSON.parse(fs.readFileSync(new URL("./fixtures/range_flights.json", import.meta.url), "utf8"));
  assert.ok(data.flights.length >= 8);
  for (const asp of [16 / 9, 4 / 3, 2000 / 994]) {
    for (const fl of data.flights) {
      const tag = `${asp.toFixed(2)} ${fl.level.key} ${fl.launcher} ${fl.pull} ${fl.angle_deg}`;
      const f = stageFrames(fl.level, fl.rig[0], fl.rig[1], VIEW, asp, TOP);
      const walls = wallBoxes(fl.level, fl.rig[0], fl.rig[1], []);
      const cam = new ScrollCamera();
      cam.cut(f.launcher);
      const tgt = new ScrollTarget();
      // The page's path (range_mode updateCamera): each snapshot feeds BoopTrack, one a frame here
      const track = new BoopTrack();
      const dt = 1 / 60;
      const rows = [];
      fl.com.forEach(([x, y], i) => {
        if (i === 0) {
          tgt.reset([x, y]);
          track.reset([x, y]);
        }
        track.snap(i / 60, i / 60, x, y);
        const air = y > groundUnder(x, y, f.box, walls) + FOLLOW.airM;
        const e = track.frame(dt, [x, y], air);
        const T = tgt.update([e.x, e.y], [e.vx, e.vy], dt, f.launcher, f.box, walls, track.gScreen);
        cam.step(T, dt, { x, y, vx: e.vx, vy: e.vy, ay: air ? -track.gScreen : 0, floorY: f.box.y0 + 0.08, minCy: f.launcher.floorCy });
        assert.ok(Math.abs(x - cam.cx) <= 0.5 * cam.w - 0.15, `${tag}: x at the edge`);
        assert.ok(y - cam.cy <= 0.5 * cam.h - cam.topM - 0.3, `${tag}: under the top band`);
        assert.ok(y - cam.cy >= -0.5 * cam.h + 0.25, `${tag}: over the bottom`);
        assert.ok(Math.hypot(cam.ax, cam.ay) <= FOLLOW.accelMax + 1e-6, tag);
        assert.ok(cam.cy >= f.launcher.floorCy - 0.2, `${tag}: a dip under the floor frame`);
        assert.equal(cam.w, f.launcher.w);
        rows.push({ vx: cam.vx, vy: cam.vy, cx: cam.cx, cy: cam.cy });
      });
      assert.equal(shakes(rows, "vx"), 0, `${tag}: a shake in x`);
      assert.equal(shakes(rows, "vy"), 0, `${tag}: a shake in y`);
    }
  }
});

test("the brace: a wall ahead eases the view so he meets it near the middle; past a broken wall it scrolls on", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const walls = [{ x0: 30, x1: 30.3, y0: 0, y1: 4 }];
  const tgt = new ScrollTarget();
  tgt.reset([20, 1]);
  const free = new ScrollTarget();
  free.reset([20, 1]);
  // 0.3 s from the wall at 30 m/s: the target holds at the brace
  const a = tgt.update([20.6, 1], [30, 0], 1 / 60, f.launcher, f.box, walls);
  const b = free.update([20.6, 1], [30, 0], 1 / 60, f.launcher, f.box, []);
  assert.ok(Math.abs(a.x - (30 - FOLLOW.braceR + (0.5 - FOLLOW.braceFrac) * f.launcher.w)) < 1e-9 || a.x <= b.x);
  for (let x = 21; x < 29.8; x += 0.5) {
    const t = tgt.update([x, 1], [30, 0], 1 / 60, f.launcher, f.box, walls);
    assert.ok(t.x <= 30 - FOLLOW.braceR + (0.5 - FOLLOW.braceFrac) * f.launcher.w + 1e-9);
  }
  // He broke through: past the wall the brace ends and the view scrolls on
  const c = tgt.update([31, 1], [25, 0], 1 / 60, f.launcher, f.box, []);
  assert.ok(c.x > 31);
  // Over a wall (his path passes above it) there is no brace
  const hi = new ScrollTarget();
  hi.reset([20, 8]);
  assert.equal(hi.wallAhead([20, 8], 30, 2, walls, 0.15), null);
  assert.equal(hi.wallAhead([20, 1], 30, 0, walls, 0.15), 30);
});

test("the scroll: Boop at about a third of the width in a steady flight, the floor frame on a low flight", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  // 12 m/s at 10 deg: a low hop; the view stays at its floor frame. (At 20 deg he tops out at 1.4 m:
  // with the floor 43 percent up the view has 2.4 m over the floor under the band, so that hop now
  // lifts it 0.4 m, one smooth way)
  const low = fly(f, 12, 10, { frames: 240 });
  for (const r of low) assert.ok(Math.abs(r.cy - f.launcher.cy) < 0.02, `${r.cy}`);
  // Steady and level: no gravity is the same as a long glide at 20 m/s
  const cam = new ScrollCamera();
  cam.cut(f.launcher);
  const tgt = new ScrollTarget();
  tgt.reset([3.2, 1]);
  let x = 3.2;
  for (let i = 0; i < 600; i++) {
    x += 20 / 60;
    cam.step(tgt.update([x, 1], [20, 0], 1 / 60, f.launcher, f.box), 1 / 60, { x, y: 1, vx: 20, vy: 0, ay: 0, floorY: 0.15 });
  }
  const fx = (x - (cam.cx - cam.w / 2)) / cam.w;
  assert.ok(fx > 0.2 && fx < 0.35, `${fx}`);
});

test("the scroll goes forward: a small rebound holds the view, and it never leaves the stage", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const tgt = new ScrollTarget();
  tgt.reset([3.2, 0.3]);
  const a = tgt.update([20, 0.3], [0, 0], 1 / 60, f.launcher, f.box);
  const b = tgt.update([20 - FOLLOW.slackM * 0.8, 0.3], [-3, 0], 1 / 60, f.launcher, f.box);
  assert.equal(b.x, a.x); // a rebound under the slack: the view holds
  const c = tgt.update([10, 0.3], [-3, 0], 1 / 60, f.launcher, f.box);
  assert.ok(c.x < a.x); // a long roll back: it follows
  const d = tgt.update([-40, 0.3], [0, 0], 1 / 60, f.launcher, f.box);
  assert.equal(d.x, f.launcher.cx); // never left of the launcher view
  const e = tgt.update([400, 0.3], [0, 0], 1 / 60, f.launcher, f.box);
  assert.ok(e.x + 0.5 * f.launcher.w <= f.box.x1 + 0.5 + 1e-9); // never past the stage's end
});

test("Again cuts back to the launcher view with no speed (the page hides it under a short fade)", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const rows = fly(f, 26, 30, { frames: 120 });
  const cam = new ScrollCamera();
  cam.cut({ ...f.launcher, cx: rows.at(-1).cx });
  cam.cut(f.launcher);
  assert.deepEqual([cam.cx, cam.cy, cam.vx, cam.vy, cam.ax, cam.ay], [f.launcher.cx, f.launcher.cy, 0, 0, 0, 0]);
});

test("the intro: a still frame for 1.0 s, a 0.25 s fade, then done; a skip ends it", () => {
  assert.equal(introAt(0.5).phase, "still");
  const mid = introAt(INTRO.stillS + INTRO.fadeS / 2);
  assert.equal(mid.phase, "fade");
  assert.ok(Math.abs(mid.fade - 0.5) < 1e-9);
  assert.equal(introAt(INTRO.stillS + INTRO.fadeS + 0.01).phase, "done");
  assert.equal(introAt(0.2, true).phase, "done");
});

test("the aim: Boop flies along the line of the drag, always forward; the pull is the drag over the stroke", () => {
  // The real drags of the repair (2026-12-07, docs/worklog/opus-range.md section 18): screen
  // directions as the page sees them (y up), a drag of 0.3 m on a stroke of 0.45 m
  const SLING = [0, 85];
  const CANNON_RANGE = [-30, 45];
  const d = 0.3;
  const r = Math.SQRT1_2 * d;
  const cases = [
    // [name, dx, dy, sling angle, cannon angle]
    ["back (left)", -d, 0, 0, 0],
    ["back and down", -r, -r, 45, 45],
    ["back and up", -r, r, 0, -30],
    ["straight down", 0, -d, 85, 45],
    ["forward (right)", d, 0, 0, 0],
    ["forward and up", r, r, 45, 45],
    ["forward and down", r, -r, 0, -30],
    ["straight up", 0, d, 85, 45],
    ["down, a little forward", 0.03, -d, 84.3, 45],
    ["up, a little back", -0.03, d, 84.3, 45],
  ];
  for (const [name, dx, dy, s, c] of cases) {
    const a = aimFromDrag(dx, dy, 0.45, SLING);
    assert.ok(Math.abs(a.angleDeg - s) < 0.1, `${name}: sling ${a.angleDeg}`);
    assert.ok(Math.abs(aimFromDrag(dx, dy, 0.45, CANNON_RANGE).angleDeg - c) < 0.1, `${name}: cannon`);
    // Never back, never down for the sling: he always goes toward the target
    assert.ok(Math.cos((a.angleDeg * Math.PI) / 180) >= 0, name);
    assert.equal(a.back, dx < 0, name);
    assert.ok(Math.abs(a.pull - Math.hypot(dx, dy) / 0.45) < 1e-9, name);
  }
  // A forward drag goes forward: the fault of the owner's play (a drag right sent him straight up)
  assert.equal(aimFromDrag(0.3, 0, 0.45, SLING).angleDeg, 0);
  // 1 to 1: a drag of the whole stroke is a full pull, further stays full
  assert.equal(aimFromDrag(-0.45, 0, 0.45, SLING).pull, 1);
  assert.equal(aimFromDrag(-2, 0, 0.45, SLING).pull, 1);
  assert.equal(aimFromDrag(-0.03, 0, 0.45, SLING, 0.08).ok, false); // a short pull cancels
  assert.equal(AIM.upWithinDeg, 15);
});

test("the drag of a full pull: page pixels (a share of the page's 16:9 height), the same at any zoom, never under the stroke", () => {
  // The owner (2026-12-07): "it just feels tight when launching like not enough space to pull it back
  // for power". Before: 16 percent of the width, 307 px at 1920 wide
  assert.equal(dragFullPx(1920, 1080), AIM.fullDragFrac * 1080);
  assert.ok(Math.abs(dragFullPx(1920, 1080) - 400) < 0.5);
  assert.ok(Math.abs(dragFullPx(1500, 1190) - AIM.fullDragFrac * 1500 * (9 / 16)) < 1e-9, "a narrow page: 9/16 of its width");
  assert.ok(Math.abs(dragFullPx(1280, 720) - AIM.fullDragFrac * 720) < 1e-9);
  // Light, middle and full lie about 120 px apart at 1080 (fine control of the power)
  assert.ok(0.3 * dragFullPx(1920, 1080) >= 119);
  // Never shorter than the launcher's stroke on the screen
  assert.equal(dragFullPx(1920, 1080, 600), 600);
  // Page pixels: the zoom does not come in (the stroke on the screen only shrinks as the view widens)
  for (const z of [1, 1.2, 2, 4]) assert.equal(dragFullPx(1920, 1080, (0.45 * 192) / z), dragFullPx(1920, 1080));
});

/** Boop's place on the page (CSS px from the top left) in a view ``fr`` on a page W x H. */
function onPage(fr, x, y, W, H) {
  return [((x - (fr.cx - 0.5 * fr.w)) / fr.w) * W, ((fr.cy + 0.5 * fr.h - y) / fr.h) * H];
}

test("room to pull: a full pull back ends 130 px or more inside the page, back and down or straight down 8 percent of its height, at every zoom", () => {
  // Boop at rest: the sling's seat 0.67 m over the launch point, the cannon's 0.37 m (seatPose)
  const seats = [seatPose(SEAT, "sling", REST_DEG.sling, 0, 0.45), seatPose(SEAT, "cannon", REST_DEG.cannon, 0, 0.3)];
  for (const [W, H] of [[1920, 1080], [1500, 1190], [1280, 720]]) {
    const f = stageFrames(S1, 3.2, 0, VIEW, W / H, 0.085);
    const D = dragFullPx(W, H);
    for (let k = 0; k <= 8; k++) {
      const fr = homeFrame(f, Math.min(planWMax(f), f.launcher.w * Math.pow(PLAN.wheelStep, k)));
      for (const st of seats) {
        const [x, y] = onPage(fr, 3.2 + st.x, st.y, W, H);
        const c = Math.SQRT1_2 * D;
        const ends = { back: [x - D, y], backDown: [x - c, y + c], down: [x, y + D] };
        const m = 130 * (H / 1080) * (W < 1600 ? 0.95 : 1); // 130 px at 1080 (123 px at 1500 wide)
        // The ground sits as low as a full pull down allows (seatUp): 48 px at 1080, 55 px at 1190
        const mDown = 0.04 * H;
        for (const [name, [ex, ey]] of Object.entries(ends)) {
          assert.ok(ex >= m && ey <= H - mDown, `${W}x${H} zoom ${fr.w.toFixed(1)} m: a full pull ${name} ends at ${ex.toFixed(0)}, ${ey.toFixed(0)}`);
        }
        // Room over him for the arrow up: under the top band
        assert.ok(y > 0.2 * H, `${W}x${H}: Boop at ${y.toFixed(0)} px`);
      }
    }
  }
});

// The six stages as the page gets them (tests/e2e/fixtures/range_flights.json keeps their geometry; a
// barrier or a target is a goal: params.need_n in server/range_levels.py)
function withGoals(lv) {
  const pieces = lv.pieces.map((p) => (p.kind === "barrier" || p.kind === "target" ? { ...p, params: { ...(p.params || {}), need_n: 1 } } : p));
  return { ...lv, pieces };
}
const STAGES = (() => {
  const data = JSON.parse(fs.readFileSync(new URL("./fixtures/range_flights.json", import.meta.url), "utf8"));
  const by = {};
  for (const fl of data.flights) {
    if (!by[fl.level.key]) by[fl.level.key] = withGoals(fl.level);
  }
  return ["s1", "s2", "s3", "s4", "s5", "s6"].map((k) => by[k]);
})();

test("a stage opens at its start zoom: Boop, the launcher and the first goal show with a margin, at most the cap", () => {
  assert.equal(STAGES.length, 6);
  for (const [W, H, tf] of [[1920, 1080, 105 / 1080], [1500, 1190, 0.085], [1280, 720, TOP]]) {
    for (const st of STAGES) {
      const f = stageFrames(st, 3.2, 0, VIEW, W / H, tf);
      const tag = `${st.key} ${W}x${H}`;
      const g = f.goal;
      assert.ok(g, `${tag}: a goal`);
      assert.ok(f.fit >= 1 && f.fit * f.launcher.w <= planWMax(f) + 1e-9, `${tag}: ${f.fit}`);
      // The start: the fit, at most the cap (Boop at least 38 px at 1920x1080); hidden only past the cap
      assert.ok(Math.abs(f.start - Math.min(f.fit, START.capZoom)) < 1e-12, `${tag}: ${f.start}`);
      assert.equal(f.goalHidden, f.fit > START.capZoom + 1e-9, tag);
      const fr = homeFrame(f, f.fit * f.launcher.w);
      const X = Math.min(g.x1, g.x0 + START.seenM);
      const Y = Math.min(g.y1, g.y0 + START.seenM);
      const right = fr.cx + 0.5 * fr.w;
      const top = fr.cy + 0.5 * fr.h - fr.topM;
      // The goal (its first 4 m) inside, with 6 percent of the view to its right and over it
      assert.ok(right - X >= START.marginFrac * fr.w - 1e-9, `${tag}: the goal's end ${X} at the edge ${right}`);
      assert.ok(top - Y >= START.marginFrac * fr.h - 1e-9, `${tag}: the goal's top ${Y} under the band at ${top}`);
      assert.ok(g.x0 >= fr.cx - 0.5 * fr.w && g.y0 >= fr.cy - 0.5 * fr.h, `${tag}: its start in the view`);
      // The launcher and Boop's seat in the view, at the same place on the page as in the play view
      const at0 = onPage(f.launcher, f.anchor[0], f.anchor[1], W, H);
      const at = onPage(fr, f.anchor[0], f.anchor[1], W, H);
      assert.ok(Math.hypot(at[0] - at0[0], at[1] - at0[1]) < 1e-6, tag);
      // The least such zoom: 2 percent closer, the goal or its margin leaves (or it is the play view)
      if (f.fit > 1 + 1e-9) {
        const c = homeFrame(f, 0.98 * f.fit * f.launcher.w);
        const out = c.cx + 0.5 * c.w - X < START.marginFrac * c.w || c.cy + 0.5 * c.h - c.topM - Y < START.marginFrac * c.h;
        assert.ok(out, `${tag}: ${f.fit} is wider than it needs`);
      }
    }
  }
  // 2026-12-08: at 1920x1080 stages 3 and 5 open at the cap (2.45 and 3.77 fit their goals); 1, 2, 4
  // and 6 keep the zoom that shows their goal. Stage 3's goal is one wheel notch away.
  const at = (i) => stageFrames(STAGES[i], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  assert.deepEqual(STAGES.map((_, i) => at(i).goalHidden), [false, false, true, false, true, false]);
  assert.ok(at(4).start === START.capZoom && at(4).fit > 3.5, `${at(4).fit}`);
  assert.ok(at(2).fit <= START.capZoom * PLAN.wheelStep * 1.03, `stage 3: ${at(2).fit}`);
  // Stage 1 at 1920x1080: the door shows at about 1.27 times the play view (Boop about 59 px tall)
  const s1 = stageFrames(STAGES[0], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  assert.ok(s1.start > 1.2 && s1.start < 1.35, `${s1.start}`);
  // A stage with no goal opens at the play view
  assert.equal(stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP).start, 1);
  assert.equal(firstGoalBox(WIDE, 3.2, 0), null);
  assert.equal(startZoom(s1, null), 1);
});

test("the start zoom is the stage's, the zoom after the wheel is the player's: Again keeps it, a new stage opens at its own", () => {
  const f1 = stageFrames(STAGES[0], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const f4 = stageFrames(STAGES[3], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const p = new PlanView();
  p.open();
  assert.ok(Math.abs(p.widthFor(f1) - f1.start * f1.launcher.w) < 1e-9, "the intro's fade goes to the start view");
  p.setStage(f1);
  assert.ok(Math.abs(p.w - f1.start * f1.launcher.w) < 1e-9 && !p.away);
  const H = homeFrame(f1, p.w);
  assert.ok(Math.abs(p.cx - H.cx) < 1e-9 && Math.abs(p.cy - H.cy) < 1e-9);
  // The wheel: his zoom from now on
  p.zoomHome(2);
  settle(p);
  const mine = p.gw;
  assert.ok(Math.abs(mine - f1.start * f1.launcher.w * PLAN.wheelStep ** 2) < 1e-9);
  // Again (a fresh rig on the same stage): his zoom
  p.clear();
  p.setStage(f1);
  assert.ok(Math.abs(p.w - mine) < 1e-9);
  // A new stage: its start zoom
  p.open();
  p.setStage(f4);
  assert.ok(Math.abs(p.w - f4.start * f4.launcher.w) < 1e-9);
  assert.ok(f4.start > f1.start, "the bricks stand 12 m out");
  // The wheel in goes to the play view and no closer
  p.zoomHome(-20);
  settle(p, 3);
  assert.ok(Math.abs(p.w - f4.launcher.w) < 1e-6);
});

test("the player's zoom: the play view at any width keeps Boop's seat at its place on the page", () => {
  const f = stageFrames(S6, 3.2, 0, VIEW, 16 / 9, TOP);
  const [ax, ay] = f.anchor;
  const at0 = onPage(f.launcher, ax, ay, 1920, 1080);
  for (const w of [10, 12, 20, planWMax(f)]) {
    const fr = homeFrame(f, w);
    const at = onPage(fr, ax, ay, 1920, 1080);
    assert.ok(Math.hypot(at[0] - at0[0], at[1] - at0[1]) < 1e-6, `${w} m: ${at} vs ${at0}`);
    assert.ok(Math.abs(fr.w / fr.h - 16 / 9) < 1e-9 && Math.abs(fr.topM / fr.h - TOP) < 1e-9);
  }
  // The widest view holds the whole stage with air over it, under the page's band: a long stage,
  // stage 1 (its 6.3 m post: the Mac's picture of 2026-12-07 showed its top under the band), and a
  // short tall stage, on three page sizes
  const TALL = { key: "t", size: [6, 9], launch: [0, 0], pieces: [] };
  for (const st of [S6, S1, TALL]) {
    for (const [pw, ph, tf] of [[1920, 1080, TOP], [1500, 1190, 0.085], [1280, 720, TOP]]) {
      const g = stageFrames(st, 3.2, 0, VIEW, pw / ph, tf);
      const wide = homeFrame(g, planWMax(g));
      const tag = `${st.key} ${pw}x${ph}`;
      assert.ok(wide.cx - wide.w / 2 <= g.box.x0 && wide.cx + wide.w / 2 >= g.box.x1, `${tag}: the whole stage across`);
      assert.ok(wide.cy + wide.h / 2 - wide.topM >= g.box.y1 + PLAN.airM - 1e-9, `${tag}: air over the stage under the band`);
      assert.ok(planWMax(g) >= PLAN.outFrac * g.overview.w - 1e-9, `${tag}: and as wide as before`);
    }
  }
  // Stage 1 at 1920x1080 (the game's box: 6.3 m tall; the band: 105 px): about 2.5 times the play
  // view (the seat sits at 0.42 of the page: more play space over it than before, 3.05 at 0.5)
  const S1T = { ...S1, size: [12, 6.3] };
  const g1 = stageFrames(S1T, 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  assert.ok(Math.abs(g1.box.y1 - 6.3) < 1e-6, `${g1.box.y1}`);
  assert.ok(planWMax(g1) > 2.4 * g1.launcher.w && planWMax(g1) < 2.7 * g1.launcher.w, `${planWMax(g1) / g1.launcher.w}`);
});

test("the aim's arrow: one arrow on the true path, its first direction the launch, its length the power", () => {
  const data = JSON.parse(fs.readFileSync(new URL("./fixtures/range_aim_paths.json", import.meta.url), "utf8"));
  for (const f of data.paths) {
    const floor = f.floor_y + AIM.floorM;
    const tag = `${f.launcher} ${f.angle_deg} deg pull ${f.pull}`;
    const ar = aimArrow(f.seat, f.angle_deg, f.pull, f.speed_mps, f.stroke_m, floor);
    assert.ok(ar.pts.length >= 2, tag);
    // Its shaft starts off Boop's body, along the path from the seat
    const s0 = Math.hypot(ar.pts[0][0] - f.seat[0], ar.pts[0][1] - f.seat[1]);
    assert.ok(s0 >= AIM_ARROW.startM - 0.02 && s0 <= AIM_ARROW.startM + 0.06, `${tag}: starts ${s0.toFixed(3)} m out`);
    // The tip is the end of the path: its length is the power (shorter only where the floor ends it)
    const want = AIM_ARROW.minM + (AIM_ARROW.maxM - AIM_ARROW.minM) * f.pull;
    assert.ok(ar.lengthM <= want + 0.06 && ar.lengthM >= 0.6 * want - 0.06, `${tag}: ${ar.lengthM.toFixed(2)} m, want ${want.toFixed(2)}`);
    // Its first direction is the aim (the launch direction), as the path's
    const d0 = (Math.atan2(ar.pts[1][1] - ar.pts[0][1], ar.pts[1][0] - ar.pts[0][0]) * 180) / Math.PI;
    if (f.pull >= 0.6) assert.ok(Math.abs(d0 - f.angle_deg) <= 4, `${tag}: starts at ${d0.toFixed(1)} deg`);
    // The head: its base on the shaft's end, the tip ahead along dir
    const b = ar.pts.at(-1);
    const hl = Math.hypot(ar.tip[0] - b[0], ar.tip[1] - b[1]);
    assert.ok(Math.abs(hl - Math.min(AIM_ARROW.headLen, 0.5 * ar.lengthM)) < 1e-6, `${tag}: head ${hl}`);
    assert.ok(ar.pts.length >= 2 && hl > 0, tag);
  }
  // Longer with the pull, at one angle
  const seat = [0, 0.6];
  const L = [0.2, 0.5, 1].map((p) => aimArrow(seat, 30, p, 4 + 12 * p, 0.45, 0.2).lengthM);
  assert.ok(L[0] < L[1] && L[1] < L[2], JSON.stringify(L));
  // The shape: a ribbon and one head, every index in range, the rim wider than the face
  const ar = aimArrow(seat, 30, 0.7, 12, 0.45, 0.2);
  const face = arrowShape(ar, 0);
  const rim = arrowShape(ar, AIM_ARROW.rimM);
  const nv = face.xy.length / 2;
  assert.equal(face.tris.length, 6 * (ar.pts.length - 1) + 3);
  assert.ok(face.tris.every((i) => i >= 0 && i < nv));
  const width = (sh, i) => Math.hypot(sh.xy[4 * i] - sh.xy[4 * i + 2], sh.xy[4 * i + 1] - sh.xy[4 * i + 3]);
  assert.ok(Math.abs(width(face, 1) - AIM_ARROW.shaftW) < 1e-9);
  assert.ok(width(rim, 1) > width(face, 1));
  const h0 = [face.xy[2 * nv - 6], face.xy[2 * nv - 5]];
  const h1 = [face.xy[2 * nv - 4], face.xy[2 * nv - 3]];
  assert.ok(Math.abs(Math.hypot(h0[0] - h1[0], h0[1] - h1[1]) - AIM_ARROW.headW) < 1e-9); // the head is wider than the shaft
});

test("the aim's dots stay on the real path: the first metres of 33 real launches", () => {
  // tests/e2e/fixtures/range_aim_paths.json (tests/server/record_range_aim_paths.py): Boop's centre
  // at 60 Hz from the seat, at the angles of the repair, a light, a middle and a full pull
  const data = JSON.parse(fs.readFileSync(new URL("./fixtures/range_aim_paths.json", import.meta.url), "utf8"));
  const distTo = (p, poly) => {
    let best = Infinity;
    for (let i = 1; i < poly.length; i++) {
      const [ax, ay] = poly[i - 1];
      const [bx, by] = poly[i];
      const dx = bx - ax;
      const dy = by - ay;
      const l2 = dx * dx + dy * dy;
      const t = l2 > 1e-12 ? Math.max(0, Math.min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2)) : 0;
      best = Math.min(best, Math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy));
    }
    return best;
  };
  let worstDeg = 0;
  let worstOff = 0;
  let checked = 0;
  for (const f of data.paths) {
    const floor = f.floor_y + AIM.floorM;
    const dotsShown = aimArc(f.seat, f.angle_deg, f.speed_mps, f.stroke_m, floor);
    const fine = [f.seat, ...aimArc(f.seat, f.angle_deg, f.speed_mps, f.stroke_m, floor, { dotM: 0.01, startM: 0, arcM: AIM.arcM + 0.3 })];
    const reach = dotsShown.length ? Math.hypot(dotsShown.at(-1)[0] - f.seat[0], dotsShown.at(-1)[1] - f.seat[1]) : 0;
    const tag = `${f.launcher} ${JSON.stringify(f.kit)} ${f.angle_deg} deg pull ${f.pull}`;
    let peak = -Infinity;
    for (const c of f.com) {
      const s = Math.hypot(c[0] - f.seat[0], c[1] - f.seat[1]);
      if (s > reach || c[1] < floor) break; // the dots end at the floor or at their length
      peak = Math.max(peak, c[1]);
      if (s < 0.3) continue;
      const off = distTo(c, fine);
      worstOff = Math.max(worstOff, off);
      assert.ok(off <= (f.pull >= 0.6 ? 0.08 : 0.2), `${tag}: ${off.toFixed(3)} m off the dots at ${s.toFixed(2)} m`);
      if (c[1] >= peak) {
        // The direction from the seat, on the rising part (past the top the angle from the seat is no measure)
        const q = fine.find((m) => Math.hypot(m[0] - f.seat[0], m[1] - f.seat[1]) >= s) || fine.at(-1);
        const real = (Math.atan2(c[1] - f.seat[1], c[0] - f.seat[0]) * 180) / Math.PI;
        const drawn = (Math.atan2(q[1] - f.seat[1], q[0] - f.seat[0]) * 180) / Math.PI;
        const e = Math.abs(real - drawn);
        if (f.pull >= 0.6) {
          worstDeg = Math.max(worstDeg, e);
          assert.ok(e <= 2.5, `${tag}: ${e.toFixed(1)} deg off at ${s.toFixed(2)} m`);
        }
      }
      checked += 1;
    }
    // Aimed down, the cannon's dots stop at the floor near the muzzle (he meets it there)
    if (f.angle_deg < 0) assert.ok(reach < 0.7, `${tag}: the dots reach ${reach.toFixed(2)} m past the floor`);
    else if (f.pull >= 0.6 && f.angle_deg >= 20) assert.ok(reach >= AIM.arcM - AIM.dotM - 1e-9, `${tag}: only ${reach.toFixed(2)} m of dots`);
  }
  assert.ok(checked > 150, `${checked} points checked`);
  assert.ok(worstDeg <= 2.5 && worstOff <= 0.2, `worst ${worstDeg} deg, ${worstOff} m`);
});

test("the buy rows say what he gets in plain words: no 'none', no 'x1.6'", () => {
  const rows = [
    [{ kind: "gear", key: "helmet", now_v: 1.0, next_v: 1.6 }, "His head gets 60% tougher."],
    [{ kind: "gear", key: "helmet", now_v: 1.6, next_v: 2.4 }, "His head gets 50% tougher."],
    [{ kind: "gear", key: "chestpad", now_v: 1.0, next_v: 1.43 }, "His chest and hips get 43% tougher."],
    [{ kind: "gear", key: "kneepads", now_v: 1.45, next_v: 2.1 }, "His legs get 45% tougher."],
    [{ kind: "launcher", key: "sling", now_v: 18, next_v: 22 }, "Launches him 22% faster."],
    [{ kind: "launcher", key: "cannon", now_v: 26, next_v: 34 }, "Launches him 31% faster."],
    [{ kind: "launcher", key: "cannon", now_v: 0, next_v: 18 }, "A new launcher: 18 m/s at a full pull."],
  ];
  for (const [o, want] of rows) {
    const line = buyLine(o);
    assert.equal(line, want);
    assert.ok(!/none|x\d/.test(line), line);
  }
  // The card shows it under each buy's name
  const eco = { next: [{ key: "helmet", name: "Helmet", tier: "Hard Hat", kind: "gear", now: "none", next: "x1.6", now_v: 1, next_v: 1.6, price: 15 }] };
  const m = cardModel({ run: { result: "weak", why: "short", goals: [] }, eco, last: {}, moneyCents: 0, levelIdx: 0, levelsOpen: 1, levelCount: 6 });
  assert.equal(m.buys[0].label, "Helmet: Hard Hat");
  assert.equal(m.buys[0].detail, "His head gets 60% tougher.");
});

test("warmth from 50 percent of the limit, sparks on gear from 75 percent", () => {
  assert.equal(warmth(0.4), 0);
  assert.equal(warmth(0.75), 0.5);
  assert.equal(warmth(1.2), 1);
  assert.equal(sparks(0.8, true), true);
  assert.equal(sparks(0.8, false), false);
  assert.equal(sparks(0.7, true), false);
});

test("the ghost's colour comes from the last result", () => {
  assert.equal(ghostKind("weak"), "soft");
  assert.equal(ghostKind("ko"), "hurt");
  assert.equal(ghostKind("pop"), "hurt");
  assert.equal(ghostKind("clear"), "clear");
});

test("the card's one line: a failed goal names its cause, a hurt Boop what happened (no advice)", () => {
  assert.match(causeLine({ result: "clear" }), /Cleared/);
  // A hurt: what and where, as a fact (the owner, 2026-12-09: the card is an info panel). Before,
  // the line gave advice ("Pull less, or wear a chest pad.").
  assert.equal(causeLine({ result: "ko", part: "pelvis", why: "crush_launch" }), "Knocked out at the launch.");
  assert.equal(causeLine({ result: "ko", part: "head", why: "crush" }), "Knocked out.");
  assert.equal(causeLine({ result: "pop", part: "leg_l", why: "tear" }), "Left leg torn off.");
  assert.equal(causeLine({ result: "pop", part: "arm_r", why: "tear" }), "Right arm torn off.");
  // The gear that the player owns does not change the line
  const hips = { result: "ko", part: "pelvis", why: "crush_launch" };
  const pad = (level) => [{ key: "chestpad", level, top: 2 }, { key: "helmet", level: 0, top: 2 }];
  for (const lv of [0, 1, 2]) assert.equal(causeLine(hips, pad(lv)), "Knocked out at the launch.");
  const chest = { result: "ko", part: "torso", why: "crush_launch", launcher: "sling" };
  for (const run of [hips, chest, { result: "pop", part: "leg_l", why: "tear" }]) {
    assert.doesNotMatch(causeLine(run, pad(0)), /pull less|wear |Too hard/i);
  }
  const soft = causeLine({ result: "weak", why: "soft", piece: "door", goals: [{ key: "door", force_n: 600, need_n: 1200, hits: 1, met: false }] });
  assert.equal(soft, "Too soft: the door took 50% of the force it needs.");
  // A goal with a plural name (2026-12-08: "the bricks took 78% of what it needs" was wrong)
  const bricks = causeLine({ result: "weak", why: "soft", piece: "bricks", goals: [{ key: "bricks", force_n: 780, need_n: 1000, hits: 1, met: false }] });
  assert.equal(bricks, "Too soft: the bricks took 78% of the force they need.");
  assert.match(causeLine({ result: "weak", why: "short", piece: "bell", goals: [{ key: "bell", hits: 0 }] }), /did not reach the bell/);
  // He passed the goal and did not touch it: the line says on which side (last_run.passed)
  const past = (passed) => causeLine({ result: "weak", why: "over", passed, piece: "glass", goals: [{ key: "glass", hits: 0 }] });
  assert.equal(past("under"), "Under: Boop flew under the glass.");
  assert.equal(past("over"), "Over: Boop flew over the glass.");
  assert.equal(past(""), "Missed: Boop flew past the glass.");
  // He came to the door over its top and bounced back off the wall over it: not "Short" (the
  // play-through of 2026-12-09: a harder pull said "did not reach the door")
  const high = (passed) => causeLine({ result: "weak", why: "short", passed, piece: "door", goals: [{ key: "door", hits: 0 }] });
  assert.equal(high("high"), "Too high: Boop hit above the door.");
  assert.equal(high(""), "Short: Boop did not reach the door.");
});

test("a launcher that his body cannot use yet: the buy line names the gear to wear first", () => {
  const held = { kind: "launcher", key: "cannon", now_v: 26, next_v: 34, use: false, held: "chestpad" };
  assert.equal(buyLine(held), "No faster launch yet: wear a better chest pad first.");
  assert.equal(buyLine({ ...held, held: "kneepads" }), "No faster launch yet: wear better kneepads first.");
  assert.equal(buyLine({ ...held, held: "" }), "No faster launch yet: his body is the limit.");
  assert.equal(buyLine({ ...held, use: true, held: "" }), "Launches him 31% faster.");
});

test("the card: two buys at most, the pay, and Next only after a clear or on an open stage", () => {
  const eco = {
    next: [
      { key: "helmet", name: "Helmet", tier: "Hard Hat", kind: "gear", now: "none", next: "x1.6", price: 30 },
      { key: "kneepads", name: "Kneepads", tier: "Foam Pads", kind: "gear", now: "none", next: "x1.6", price: 45 },
      { key: "sling", name: "Sling", tier: "Thick Band", kind: "launcher", now: "18 m/s", next: "22 m/s", price: 60 },
    ],
  };
  const clear = cardModel({ run: { result: "clear" }, eco, last: { total_cents: 5000 }, moneyCents: 5000, levelIdx: 0, levelsOpen: 1, levelCount: 6 });
  assert.equal(clear.buys.length, 2);
  assert.equal(clear.payCents, 5000);
  assert.equal(clear.next, true);
  assert.equal(clear.primary, "next");
  assert.deepEqual(clear.buys.map((b) => b.ok), [true, true]);
  const weak = cardModel({ run: { result: "weak", why: "short", goals: [] }, eco, last: { total_cents: 400 }, moneyCents: 400, levelIdx: 0, levelsOpen: 1, levelCount: 6 });
  assert.equal(weak.next, false);
  assert.equal(weak.primary, "again");
  assert.deepEqual(weak.buys.map((b) => b.ok), [false, false]);
  const last = cardModel({ run: { result: "clear" }, eco, last: {}, moneyCents: 0, levelIdx: 5, levelsOpen: 6, levelCount: 6 });
  // A tear: the line states it, with no material advice (before 2026-12-09: "... A firmer material
  // holds together." once the swatches showed)
  const tear = { result: "pop", part: "arm_l", why: "tear" };
  assert.equal(cardModel({ run: tear, eco, last: {}, moneyCents: 0, levelIdx: 5, levelsOpen: 6, levelCount: 6, materialsOpen: true }).line, "Left arm torn off.");
  assert.ok(!cardModel({ run: tear, eco, last: {}, moneyCents: 0, levelIdx: 1, levelsOpen: 6, levelCount: 6 }).line.includes("material"));
  assert.equal(last.next, false);
  assert.match(last.line, /All six stages cleared/);
});

test("part centres from the surface positions", () => {
  const surf = parseSurfPart("0011");
  assert.deepEqual([...surf], [0, 0, 1, 1]);
  const pos = new Float32Array([0, 0, 0, 2, 0, 0, 0, 4, 0, 0, 6, 0]);
  const out = new Float64Array(7 * 3);
  const counts = partCentroids(pos, surf, 7, out);
  assert.equal(counts[0], 2);
  assert.deepEqual([out[0], out[1], out[2]], [1, 0, 0]);
  assert.deepEqual([out[3], out[4], out[5]], [0, 5, 0]);
});

test("a barrier break throws 18 to 24 chunks on with Boop", () => {
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (const [mat, len] of [["cardboard", 6], ["glass", 8], ["wood", 4], ["brick", 6.5]]) {
    const vel = [11, 3];
    const chunks = debrisChunks(mat, len, vel, 0.1, rnd);
    assert.ok(chunks.length >= DEBRIS.min && chunks.length <= DEBRIS.max, `${mat}: ${chunks.length} chunks`);
    // Every chunk flies on along Boop's way (forward), most of them fast
    const fwd = chunks.map((c) => (c.v[0] * 11 + c.v[1] * 3) / Math.hypot(11, 3));
    assert.ok(fwd.every((f) => f > 0), `${mat}: a chunk flies back`);
    const mean = fwd.reduce((a, b) => a + b, 0) / fwd.length;
    assert.ok(mean > 0.5 * Math.hypot(11, 3), `${mat}: chunks too slow (${mean.toFixed(2)} m/s)`);
    assert.ok(chunks.every((c) => c.t >= -0.5 && c.t <= 0.5 && c.size.every((v) => v > 0)));
    // Most start near where Boop went through
    const near = chunks.filter((c) => Math.abs(c.t - 0.1) * len < 0.3).length;
    assert.ok(near >= Math.round(DEBRIS.nearHit * chunks.length), `${mat}: ${near} near the hit`);
  }
  // A slow push still throws the chunks clear
  const slow = debrisChunks("brick", 6, [0.2, 0], 0, rnd);
  assert.ok(slow.every((c) => c.v[0] >= DEBRIS.minSpeed * DEBRIS.carry[0] * Math.cos(0.5) - 1e-9));
  // The pool holds four breaks
  assert.ok(DEBRIS.pool >= 4 * DEBRIS.max);
});

test("the Range's contact sounds: one landing thump, two fading bounces, then silence", () => {
  const g = new RangeContactGate();
  assert.equal(g.admit({ speed: 5 }, 0), false); // at the launcher
  g.setPhase("flight", 10);
  assert.equal(g.admit({ speed: 5 }, 10.1), false); // the launcher's own push
  assert.equal(g.admit({ speed: 1.0 }, 10.5), false); // too soft for a landing
  assert.equal(g.admit({ speed: 4 }, 10.6), 0); // the landing
  assert.equal(g.admit({ speed: 4 }, 10.7), false); // too soon
  assert.equal(g.admit({ speed: 2.0 }, 11.0), false); // a roll, not a bounce
  assert.equal(g.admit({ speed: 3 }, 11.0), RANGE_SOUND.bounceDb[1]);
  assert.equal(g.admit({ speed: 3 }, 11.4), RANGE_SOUND.bounceDb[2]);
  assert.equal(g.admit({ speed: 9 }, 12.0), false); // the run's three are gone
  g.setPhase("tally", 13);
  assert.equal(g.admit({ speed: 9 }, 13.5), false); // the card is up
  g.setPhase("room", 14);
  g.setPhase("flight", 15);
  assert.equal(g.admit({ speed: 3 }, 15.5), 0); // a new run
  assert.ok(RANGE_SOUND.bounceDb[1] < 0 && RANGE_SOUND.bounceDb[2] < RANGE_SOUND.bounceDb[1]);
  assert.ok(20 * Math.log10(RANGE_SOUND.airScale) <= -12 && 20 * Math.log10(RANGE_SOUND.airScale) >= -15);
});

test("starts per second: whole seconds and the busiest window", () => {
  const log = [0.1, 0.2, 0.3, 1.05, 1.1, 1.2, 1.25, 3.0].map((t) => ({ t: t + 100, kind: "x" }));
  const r = startsPerSecond(log, 100);
  assert.deepEqual(r.bins, [3, 4, 0, 1]);
  assert.equal(r.most, 5); // 0.3 .. 1.25
  assert.equal(r.total, 8);
});

test("the air and the stretch creak play in flight only on the Range, and as usual in the room", () => {
  for (const phase of ["room", "tally", "off", ""]) {
    assert.deepEqual(rangeLoopLevels(true, phase), { air: 0, stretch: 0 });
  }
  const f = rangeLoopLevels(true, "flight");
  assert.ok(f.air > 0 && f.air <= RANGE_SOUND.airScale && f.stretch > 0 && f.stretch <= 0.3);
  assert.deepEqual(rangeLoopLevels(false, "tally"), { air: 1, stretch: 1 });
});

test("each stage and each launcher starts at its own rest angle, then keeps its own last aim", () => {
  const rests = {};
  assert.equal(restAngleFor(rests, 1, "sling"), REST_DEG.sling);
  rests["1|sling"] = 70; // stage 2's high lob
  assert.equal(restAngleFor(rests, 2, "cannon"), REST_DEG.cannon); // stage 3's cannon does not take it
  assert.equal(restAngleFor(rests, 2, "sling"), REST_DEG.sling);
  assert.equal(restAngleFor(rests, 1, "sling"), 70);
});

test("the Spring Cannon's breech stays over the floor at every aim angle", () => {
  const C = SEAT.cannon;
  for (let deg = -30; deg <= 85; deg += 0.5) {
    const low = C.pivot[1] + cannonLift(deg) + cannonLowest(deg);
    assert.ok(low >= C.margin_m - 1e-9, `${deg} deg: ${low}`);
  }
  // At its rest the lift stays small: a short post
  assert.ok(cannonLift(REST_DEG.cannon) < 0.35);
});

test("Boop's seat on the page is the server's seat (server/range_world.py seat_pose)", () => {
  // Numbers from the server's seat_pose (com_h 0.204)
  const seat = { ...SEAT, com_h_m: 0.204 };
  const cases = [
    ["sling", 20, 0.7, 0.45, [-0.296003, 0.562264, 0]],
    ["sling", 0, 1.0, 0.65, [-0.65, 0.67, 0]],
    ["sling", 85, 0.0, 0.45, [0.0, 0.67, 0]],
    ["sling", -10, 0.5, 0.6, [-0.295442, 0.722094, 0]],
    ["cannon", 14, 0.8, 0.3, [-0.185841, 0.349963, -1.32645]],
    ["cannon", -30, 1.0, 0.3, [-0.223205, 0.477846, -2.094395]],
    ["cannon", 45, 0.0, 0.3, [0.020711, 0.62397, -0.785398]],
    ["cannon", 70, 0.5, 0.3, [-0.067101, 0.534947, -0.349066]],
  ];
  for (const [l, a, p, d, want] of cases) {
    const got = seatPose(seat, l, a, p, d);
    assert.ok(Math.abs(got.x - want[0]) < 1e-5 && Math.abs(got.y - want[1]) < 1e-5 && Math.abs(got.rot - want[2]) < 1e-5, `${l} ${a} ${p}`);
  }
});

test("Boop sits in the launcher at every aim and pull: in the sling's pouch over the floor, in the cannon's trough", () => {
  const C = SEAT.cannon;
  for (let deg = -30; deg <= 85; deg += 5) {
    for (let p = 0; p <= 1.0001; p += 0.25) {
      const sl = seatPose(SEAT, "sling", deg, p, 0.65);
      assert.ok(sl.y >= SEAT.com_h_m + SEAT.clear_m - 1e-9, `sling ${deg} ${p}`); // his feet off the floor
      assert.ok(sl.x <= SEAT.sling.pouch[0] + 1e-9); // drawn back, never forward of the fork
      if (deg > 45) continue; // the cannon aims from -30 to 45 deg
      const cn = seatPose(SEAT, "cannon", deg, p, 0.3);
      const a = (deg * Math.PI) / 180;
      const py = C.pivot[1] + cannonLift(deg);
      // On the barrel's axis, between the breech and the rim, his up axis along the barrel
      const r = (cn.x - C.pivot[0]) * Math.cos(a) + (cn.y - py) * Math.sin(a);
      const off = -(cn.x - C.pivot[0]) * Math.sin(a) + (cn.y - py) * Math.cos(a);
      assert.ok(Math.abs(off) < 1e-9);
      assert.ok(r > -C.back_m && r < C.front_m, `cannon ${deg} ${p}: ${r}`);
      assert.ok(Math.abs(cn.rot - (a - Math.PI / 2)) < 1e-12);
    }
  }
});

test("the pull squashes him along the pull and the release whips the band past the fork", () => {
  assert.deepEqual(pullSquash("sling", 0), [1, 1]);
  const [ax, la] = pullSquash("sling", 1);
  assert.deepEqual([ax, la], BEATS.squash.sling);
  const [cx] = pullSquash("cannon", 1);
  assert.ok(cx < ax); // the spring squashes him more than the band
  // The whip: from the draw, past the fork by about BEATS.whipOvershoot of it, then at rest
  const d = 0.6;
  assert.equal(whipAt(0, d), -d);
  let over = 0;
  for (let t = 0; t < 0.5; t += 0.002) over = Math.max(over, whipAt(t, d));
  assert.ok(Math.abs(over / d - BEATS.whipOvershoot) < 0.03, `${over / d}`);
  assert.ok(Math.abs(whipAt(2 * BEATS.whipSettleS, d)) < 0.01 * d);
  // The cannon's recoil goes out to CANNON.recoilM and back to 0
  let rmax = 0;
  for (let t = 0; t < 0.4; t += 0.001) rmax = Math.max(rmax, recoilAt(t));
  assert.ok(Math.abs(rmax - CANNON.recoilM) < 1e-3);
  assert.equal(recoilAt(CANNON.recoilOutS + CANNON.recoilBackS + 0.01), 0);
});

test("the body's render transform moves his centre to the seat, turns him, and squashes round the pivot", () => {
  const c = [2.4, 0.2, 0.01];
  const s = [3.0, 0.6, 0.01];
  const id = bodyMatrix(c, c, 0, [1, 0], 1, 1, [0, 0]);
  assert.deepEqual(applyMatrix(id, [1, 2, 3]).map((v) => +v.toFixed(12)), [1, 2, 3]);
  const m = bodyMatrix(c, s, -Math.PI / 2, [1, 0], 1, 1, [0, 0]);
  const at = applyMatrix(m, c);
  assert.ok(Math.hypot(at[0] - s[0], at[1] - s[1]) < 1e-12);
  // His head (0.2 m over his centre) lies ahead along x after a turn of -90 deg
  const head = applyMatrix(m, [c[0], c[1] + 0.2, c[2]]);
  assert.ok(Math.abs(head[0] - (s[0] + 0.2)) < 1e-12 && Math.abs(head[1] - s[1]) < 1e-12);
  // With a squash the pivot stays put: the point that lands on the pivot does not move
  const u = [Math.cos(0.4), Math.sin(0.4)];
  const p = [s[0] - 0.2 * u[0], s[1] - 0.2 * u[1]];
  const sq = bodyMatrix(c, s, 0, u, 0.8, 1.1, p);
  const pre = [c[0] + (p[0] - s[0]), c[1] + (p[1] - s[1]), c[2]];
  const q = applyMatrix(sq, pre);
  assert.ok(Math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-12);
});

test("the backdrop covers the frame at any stage width (60 to 300 m), within its pools", () => {
  for (const width of [60, 120, 200, 300]) {
    const S = { key: "w", size: [width, 9], launch: [0, 0], pieces: [] };
    for (const asp of [16 / 9, 4 / 3, 2000 / 994]) {
      const f = stageFrames(S, 3.2, 0, VIEW, asp, TOP);
      for (const fr of [f.launcher, f.overview]) {
        for (const [name, L] of [
          ["posts", LAYERS.posts],
          ["mid", LAYERS.mid],
          ["clouds", LAYERS.clouds],
        ]) {
          const half = layerHalfWidth(fr.w, fr.h, 22, L.z);
          const [k0, k1] = layerSlots(fr.cx, half, L.period);
          assert.ok(k0 * L.period <= fr.cx - half && k1 * L.period >= fr.cx + half, `${width} ${name}`);
          const n = k1 - k0 + 1;
          // The posts thin out (every second) on an overview wider than their pool; the others fit
          if (name !== "posts") assert.ok(n <= L.pool, `${width} m ${name}: ${n} slots`);
          else assert.ok(Math.ceil(n / Math.max(1, Math.ceil(n / L.pool))) <= L.pool);
        }
        // The far hills (one strip, shifted by whole periods) cover the frame
        const hh = layerHalfWidth(fr.w, fr.h, 22, LAYERS.hills.z);
        assert.ok(0.5 * LAYERS.hills.width - 0.5 * LAYERS.hills.period >= hh, `${width} m hills`);
        // The far plane takes in the far layers
        assert.ok(farFor(fr.h, 22) >= cameraDistance(fr.h, 22) + LAYERS.hills.z + 50);
      }
    }
  }
  // A slot keeps its own look when it comes back into view
  assert.equal(slotHash(17, 3), slotHash(17, 3));
  assert.notEqual(slotHash(17, 3), slotHash(18, 3));
});

test("the goal sign: a quiet shape at the edge while the goal is out of view, fuller as Boop comes near", () => {
  const frame = { cx: 4, cy: 1.5, w: 6.8, h: 3.825, topM: 0.5 };
  assert.equal(goalSign(frame, { x: 6, y: 1 }, 2), null); // in view: no sign
  const far = goalSign(frame, { x: 120, y: 1 }, 2);
  const near = goalSign(frame, { x: 12, y: 1 }, 2);
  assert.equal(far.side, 1);
  assert.ok(near.near > far.near);
  assert.ok(far.yFrac >= GOAL_SIGN.edgeFrac && far.yFrac <= 1 - GOAL_SIGN.edgeFrac);
  const high = goalSign(frame, { x: 40, y: 50 }, 2);
  assert.equal(high.yFrac, 1 - GOAL_SIGN.edgeFrac); // clamped under the top band
  assert.equal(goalSign(frame, { x: -30, y: 1 }, 2).side, -1);
});

test("the bell's clear says the bell", () => {
  const bell = causeLine({ result: "clear", goals: [{ key: "bell", kind: "target", met: true }] });
  assert.ok(bell.includes("rang the bell"));
  const wall = causeLine({ result: "clear", goals: [{ key: "door", kind: "barrier", met: true }] });
  assert.ok(wall.includes("broke through"));
});

test("the scroll goes forward only: a target that stops dead does not shake the view", () => {
  // A target at 4 to 16 m/s that holds at once (the brace before a wall, a dead stop): the view eases
  // to a stop. A short overshoot (under FOLLOW.holdBackM) stays: no turn back at all. A longer one (a
  // dead stop from a high speed) settles back in one slow move: no shake, and it ends at the target.
  for (const v of [4, 10, 16]) {
    const cam = new ScrollCamera();
    cam.cut({ cx: 0, cy: 2, w: 6.8, h: 3.825, topM: 0 });
    let x = 0;
    let minV = 0;
    let peak = 0;
    const rows = [];
    for (let i = 0; i < 300; i++) {
      const moving = i < 60;
      if (moving) x += v / 60;
      cam.step({ x, y: 2, vx: moving ? v : 0, vy: 0, ay: 0 }, 1 / 60);
      rows.push({ vx: cam.vx, vy: cam.vy, cx: cam.cx, cy: cam.cy });
      if (i > 60) minV = Math.min(minV, cam.vx);
      peak = Math.max(peak, cam.cx - x);
    }
    assert.equal(shakes(rows, "vx"), 0, `${v} m/s: a shake`);
    if (peak < FOLLOW.holdBackM) assert.ok(minV >= 0, `${v} m/s: a short overshoot turned back (${minV.toFixed(3)} m/s)`);
    assert.ok(cam.cx - x < FOLLOW.holdBackM + 1e-6 && cam.cx - x > -0.05, `${v} m/s: ends ${(cam.cx - x).toFixed(2)} m from the target`);
  }
});

// ---- The page's timing (docs/worklog/opus-range.md section 21) ------------------------------------
// How snapshots reach a page and when its frames see them. Seeded: each run is the same.
function seeded(seed) {
  let v = seed >>> 0;
  return () => (v = (Math.imul(v, 1664525) + 1013904223) >>> 0) / 4294967296;
}

// The server: tick i carries the flight's point i (sim time i / 60). A fixed-rate loop: tick i is due at
// i / (60 pace); a slow tick (a stall) delays it, and the late ticks then run back to back
function serverWall(n, pace, stalls, rand) {
  const w = [];
  for (let i = 0; i < n; i++) {
    const due = i / (60 * pace);
    let work = (3 + 2 * rand()) / 1000;
    for (const st of stalls) if (st.i === i) work += st.ms / 1000;
    if (pace < 1) work = Math.max(work, 1 / (60 * pace)); // a server that cannot keep up: each tick this slow
    w.push(i === 0 ? due : Math.max(due, w[i - 1] + work));
  }
  return w;
}

/**
 * A flight on a page: frames at ``fps`` (each 0.8 to 1.2 of the mean). The page's main thread is busy
 * for a share of each frame (0.85 under 55 fps: a CPU renderer), and a snapshot that arrives then is
 * handled at the end of it. A frame draws Boop between the last two snapshots it has, and a snapshot
 * with a contact at once (client/src/state.js sampleFrame). Stalls: a slow server tick at each
 * contact (``contactStallMs``) or every 12 to 42 ticks (``randomStallMs``, 0.5 to 1.5 of it); ``pace``:
 * a server behind real time. The camera takes the page's path (range_mode updateCamera): each snapshot
 * feeds BoopTrack as it is handled (a second at the seat before the launch), and the camera steps on
 * real time. Returns the frames, with ``recordedUntil``: the recorded flight ends there (a knock-out
 * ends in the air; the page gets more).
 */
/** A recorded flight's exit speed (m/s): his fastest move in the first 12 ticks (the push ends in them). */
function launchSpeed(fl) {
  let v = 0;
  for (let i = 1; i < Math.min(13, fl.com.length); i++) v = Math.max(v, Math.hypot(fl.com[i][0] - fl.com[i - 1][0], fl.com[i][1] - fl.com[i - 1][1]) * 60);
  return v;
}

function pageFlight(fl, f, walls, { fps, pace = 1, contactStallMs = 0, randomStallMs = 0, seed = 1 }) {
  const rand = seeded(seed);
  const P = fl.com;
  const n = P.length;
  const contact = P.map((p, i) => {
    if (i === 0 || i === n - 1) return false;
    const ax = (P[i + 1][0] - 2 * p[0] + P[i - 1][0]) * 3600;
    const ay = (P[i + 1][1] - 2 * p[1] + P[i - 1][1]) * 3600;
    return Math.hypot(ax, ay + FOLLOW.g) > 60;
  });
  const stalls = [];
  if (contactStallMs) contact.forEach((c, i) => c && stalls.push({ i, ms: contactStallMs }));
  if (randomStallMs) for (let i = 5; i < n; i += 12 + Math.floor(30 * rand())) stalls.push({ i, ms: randomStallMs * (0.5 + rand()) });
  const wall = serverWall(n, pace, stalls, rand);
  const arrive = wall.map((t) => t + 0.002 + 0.003 * rand());
  const busy = fps >= 55 ? 0.3 : 0.85;
  const frames = [];
  for (let F = arrive[0] + 0.001; F < arrive[n - 1] + 0.2; F += (1 / fps) * (0.8 + 0.4 * rand())) frames.push(F);
  const handled = arrive.map((a) => {
    for (let k = 0; k < frames.length; k++) {
      const f0 = frames[k];
      const busyEnd = f0 + busy * ((k + 1 < frames.length ? frames[k + 1] : f0 + 1 / fps) - f0);
      if (a < f0) return a;
      if (a < busyEnd) return busyEnd;
    }
    return a;
  });
  const cam = new ScrollCamera();
  cam.cut(f.launcher);
  const tgt = new ScrollTarget();
  const track = new BoopTrack();
  const minCy = f.launcher.floorCy;
  const rows = [];
  let last = -1;
  let prevF = null;
  for (const F of frames) {
    let cur = -1;
    for (let i = 0; i < n; i++) if (handled[i] <= F) cur = i;
    if (cur < 0) continue;
    const prev = cur > 0 && handled[cur - 1] <= F ? cur - 1 : -1;
    let u = 1;
    if (prev >= 0 && !contact[cur]) u = Math.min(1, Math.max(0.05, (F - handled[cur]) / Math.max(0.004, wall[cur] - wall[prev])));
    const c = prev >= 0 ? [P[prev][0] + (P[cur][0] - P[prev][0]) * u, P[prev][1] + (P[cur][1] - P[prev][1]) * u] : P[cur].slice();
    if (prevF == null) {
      for (let i = -60; i < 0; i++) track.snap(i / 60, wall[0] + i / (60 * pace), c[0], c[1]);
      track.reset(c);
      tgt.reset(c);
      // The page knows the launch (range_mode: pull times the launcher's power, along the aim)
      const a = (fl.angle_deg * Math.PI) / 180;
      track.kick(launchSpeed(fl) * Math.cos(a), launchSpeed(fl) * Math.sin(a));
    }
    for (let i = last + 1; i <= cur; i++) track.snap(i / 60, wall[i], P[i][0], P[i][1]);
    last = Math.max(last, cur);
    const dt = Math.min(TRACK.maxDtS, prevF == null ? 1 / 60 : F - prevF);
    const air = c[1] > groundUnder(c[0], c[1], f.box, walls) + FOLLOW.airM;
    const e = track.frame(dt, c, air);
    const T = tgt.update([e.x, e.y], [e.vx, e.vy], dt, f.launcher, f.box, walls, track.gScreen);
    cam.step(T, dt, { x: e.x, y: e.y, vx: e.vx, vy: e.vy, ay: air ? -track.gScreen : 0, floorY: f.box.y0 + 0.08, minCy });
    rows.push({ t: F, x: c[0], y: c[1], cx: cam.cx, cy: cam.cy, ax: cam.ax, ay: cam.ay, w: cam.w, h: cam.h, topM: cam.topM });
    prevF = F;
  }
  rows.recordedUntil = handled[n - 1];
  return rows;
}

// The proof's shake (tests/e2e/range_page_proof.py camera_check) by the page's clock: the view turns
// within 0.4 s of its last turn, 2 cm or more from it. Returns the shakes ([t, metres]).
function pageShakes(rows, key) {
  const out = [];
  let sign = 0;
  let last = null;
  for (let i = 1; i < rows.length; i++) {
    const a = rows[i - 1];
    const b = rows[i];
    if (!(b.t > a.t)) continue;
    const v = (b[key] - a[key]) / (b.t - a.t);
    if (Math.abs(v) < 0.05) continue;
    const sg = v > 0 ? 1 : -1;
    if (sign && sg !== sign) {
      if (last && b.t - last.t < 0.4 && Math.abs(a[key] - last.p) >= 0.02) out.push([+b.t.toFixed(3), +Math.abs(a[key] - last.p).toFixed(3)]);
      last = { t: b.t, p: a[key] };
    }
    sign = sg;
  }
  return out;
}

test("real flights at a page's frame rates, with late ticks and a slow server, at zoom 1 and the start zoom: in the frame, no shake", () => {
  // The owner's camera job (2026-12-07): smooth by design at 60, 30, 16 and 10 frames a second, with
  // stalls and at half pace. 18 real flights (walls, rebounds, knock-outs), 4 windows, 3 seeds each.
  // The windows: [aspect, the top band's share] (the band is about 100 px high): 1280x720,
  // 1920x1080, 1500x1190 and 2000x994 (a wide one: the shortest view, 5 m high)
  const WINDOWS = [
    [16 / 9, 0.14],
    [16 / 9, 0.093],
    [1500 / 1190, 0.085],
    [2000 / 994, 0.1],
  ];
  const data = JSON.parse(fs.readFileSync(new URL("./fixtures/range_flights.json", import.meta.url), "utf8"));
  assert.ok(data.flights.length >= 18);
  const CASES = [
    { fps: 60 },
    { fps: 30 },
    { fps: 16 },
    { fps: 10 },
    { fps: 16, contactStallMs: 60 },
    { fps: 30, contactStallMs: 60 },
    { fps: 16, randomStallMs: 70 },
    { fps: 30, randomStallMs: 70 },
    { fps: 10, randomStallMs: 70 },
    { fps: 60, pace: 0.5 },
    { fps: 30, pace: 0.5 },
    { fps: 16, pace: 0.5 },
    { fps: 10, pace: 0.5 },
  ];
  for (const C of CASES) {
    for (const fl of data.flights) {
      for (const [asp, top] of WINDOWS) {
        // At the play view's zoom (1) and at the stage's start zoom (a stage opens there)
        for (const [seed, zoom] of [[1, "one"], [2, "one"], [3, "one"], [1, "start"], [2, "start"], [3, "start"]]) {
          const tag = `${JSON.stringify(C)} ${fl.level.key} ${fl.launcher} ${fl.pull} ${fl.angle_deg} aspect ${asp.toFixed(2)} top ${top} seed ${seed} zoom ${zoom}`;
          const f0 = stageFrames(withGoals(fl.level), fl.rig[0], fl.rig[1], VIEW, asp, top);
          const f = zoom === "start" ? { ...f0, launcher: homeFrame(f0, f0.start * f0.launcher.w) } : f0;
          const walls = wallBoxes(fl.level, fl.rig[0], fl.rig[1], []);
          const rows = pageFlight(fl, f, walls, { ...C, seed });
          assert.deepEqual(pageShakes(rows, "cx"), [], `${tag}: a shake in x`);
          assert.deepEqual(pageShakes(rows, "cy"), [], `${tag}: a shake in y`);
          for (const r of rows) {
            assert.ok(r.w === f.launcher.w && r.h === f.launcher.h, `${tag}: a zoom`);
            assert.ok(Math.hypot(r.ax, r.ay) <= FOLLOW.accelMax + 1e-6, `${tag}: the acceleration`);
            if (r.t > rows.recordedUntil) continue;
            // Boop's centre stays 0.25 m inside the frame (measured: 0.34 m or more)
            const at = `${tag} at ${r.t.toFixed(3)} s`;
            assert.ok(0.5 * r.w - Math.abs(r.x - r.cx) >= 0.25, `${at}: at the side`);
            assert.ok(0.5 * r.h - r.topM - (r.y - r.cy) >= 0.25, `${at}: under the top band`);
            assert.ok(r.y - r.cy + 0.5 * r.h >= 0.25, `${at}: at the bottom`);
          }
        }
      }
    }
  }
});

// ---- The camera's parts and the planning view (docs/RANGE.md section 8) ------------------------
test("BoopTrack: his speed from the snapshots' sim times, not his drawn place: a late tick is no spike", () => {
  // 10 m/s forward. Tick 30 comes 100 ms late, then the late ticks run back to back (4 ms apart).
  // A frame at 60 fps draws the newest snapshot; a speed from his drawn place would spike to 60 m/s.
  const track = new BoopTrack();
  const wall = [];
  for (let i = 0; i < 90; i++) wall.push(i < 30 ? i / 60 : Math.max(i / 60, (i === 30 ? 29 / 60 + 0.1 : wall[i - 1] + 0.004)));
  track.reset([0, 1]);
  let next = 0;
  let maxV = 0;
  let minAfter = Infinity;
  for (let t = 0; t < 1.4; t += 1 / 60) {
    while (next < 90 && wall[next] <= t) {
      track.snap(next / 60, wall[next], (10 * next) / 60, 1);
      next++;
    }
    const e = track.frame(1 / 60, [(10 * Math.max(0, next - 1)) / 60, 1], false);
    maxV = Math.max(maxV, e.vx);
    if (t > wall[36] + 0.1 && next < 90) minAfter = Math.min(minAfter, e.vx);
  }
  assert.ok(maxV <= 10.5, `a spike: ${maxV.toFixed(2)} m/s`);
  assert.ok(minAfter >= 9.5, `no speed after the catch-up: ${minAfter.toFixed(2)} m/s`);
});

test("BoopTrack: a server at half pace shows him at half speed and falling at g / 4", () => {
  const track = new BoopTrack();
  track.reset([0, 1]);
  let e = null;
  for (let i = 0; i < 120; i++) {
    track.snap(i / 60, i / 30, (10 * i) / 60, 1);
    e = track.frame(1 / 30, [(10 * i) / 60, 1], false);
  }
  assert.ok(Math.abs(track.pace - 0.5) < 0.02, `pace ${track.pace}`);
  assert.ok(Math.abs(e.vx - 5) < 0.2, `vx ${e.vx}`);
  assert.ok(Math.abs(track.gScreen - FOLLOW.g / 4) < 0.1, `g ${track.gScreen}`);
});

test("BoopTrack: a jump of his place (the discontinuity flag, a new rig) is no speed", () => {
  const track = new BoopTrack();
  track.reset([0, 1]);
  for (let i = 0; i < 30; i++) {
    track.snap(i / 60, i / 60, (4 * i) / 60, 1);
    track.frame(1 / 60, [(4 * i) / 60, 1], false);
  }
  track.forget();
  track.snap(30 / 60, 30 / 60, 20, 1); // 18 m on in one tick
  const e = track.frame(1 / 60, [20, 1], false);
  assert.ok(Math.abs(e.vx - 4) < 0.1, `vx ${e.vx}`);
  // With no flag, a move faster than TRACK.maxSpeed is a jump too
  track.snap(31 / 60, 31 / 60, 60, 1);
  assert.ok(Math.abs(track.frame(1 / 60, [60, 1], false).vx - 4) < 0.1);
});

test("groundUnder: the floor, or the top of a solid piece right under him", () => {
  const box = { x0: -2, x1: 20, y0: 0, y1: 6 };
  const ledge = { x0: 1, x1: 2, y0: 0, y1: 1 };
  const shelf = { x0: 0, x1: 5, y0: 2, y1: 2.2 };
  assert.equal(groundUnder(1.5, 1.3, box, [ledge, shelf]), 1); // on the ledge
  assert.equal(groundUnder(3, 1.3, box, [ledge, shelf]), 0); // beside it
  assert.equal(groundUnder(1.5, 0.5, box, [ledge]), 0); // in front of its face, not on it
  assert.equal(groundUnder(4, 1.0, box, [shelf]), 0); // a shelf over him is no ground
  assert.equal(groundUnder(4, 2.6, box, [shelf]), 2.2);
});

function planAt(f) {
  const p = new PlanView();
  p.setStage(f);
  return p;
}
function settle(p, s = 2) {
  const out = [];
  for (let t = 0; t < s; t += 1 / 60) out.push({ ...p.step(1 / 60) });
  return out;
}

test("the planning view starts at the play view and moves only when the player moves it", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const p = planAt(f);
  for (const fr of settle(p)) {
    assert.deepEqual([fr.cx, fr.cy, fr.w, fr.h], [f.launcher.cx, f.launcher.cy, f.launcher.w, f.launcher.h]);
    assert.ok(Math.abs(fr.topM - f.launcher.topM) < 1e-12);
  }
  assert.equal(p.away, false);
});

test("the wheel zooms round the pointer, from the play view out to the whole stage, with no overshoot", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const p = planAt(f);
  // The point under the pointer (at 20 percent across, at the bottom edge) stays under it (the stage's
  // left end stops a zoom out round a point further right: the view shows 0.5 m past it at most)
  const before = frameAt(p.frame, 0.2, 1);
  p.zoom(1, 0.2, 1);
  const rows = settle(p);
  const after = frameAt(p.frame, 0.2, 1);
  assert.ok(Math.hypot(after[0] - before[0], after[1] - before[1]) < 1e-3, `${before} ${after}`);
  assert.ok(Math.abs(p.w - f.launcher.w * PLAN.wheelStep) < 1e-3);
  for (let k = 1; k < rows.length; k++) assert.ok(rows[k].w >= rows[k - 1].w - 1e-12 && rows[k].w <= p.gw + 1e-9, "no overshoot");
  assert.equal(p.away, true);
  // Out past the whole stage (PLAN.outFrac of it) and no further; in to the play view and no closer
  p.zoom(40, 0.5, 0.5);
  settle(p, 3);
  assert.ok(Math.abs(p.w - planWMax(f)) < 1e-3);
  assert.ok(planWMax(f) >= 1.5 * f.overview.w);
  p.zoom(-40, 0.5, 0.5);
  settle(p, 3);
  assert.ok(Math.abs(p.w - f.launcher.w) < 1e-3);
  // Never under the floor frame, at any step of the way
  p.zoom(3, 0.5, 0);
  for (const fr of settle(p)) assert.ok(fr.cy >= Math.min(homeFrame(f, fr.w).cy, homeFrame(f, fr.w).floorCy) - 1e-9);
});

test("a drag in open space pans 1 to 1 (the stage stays under the pointer); the view stays over the stage", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const p = planAt(f);
  const cx0 = p.cx;
  p.drag(-384, 0, 1920); // the pointer goes 384 px left: the view goes 2 m right
  assert.ok(Math.abs(p.cx - (cx0 + 2)) < 1e-9);
  assert.ok(Math.abs(p.gx - p.cx) < 1e-9, "the goal goes with it: no ease back");
  p.drag(0, 384, 1920); // down: the view goes up 2 m
  assert.ok(Math.abs(p.cy - (f.launcher.cy + 2)) < 1e-9);
  p.drag(0, -5000, 1920); // far up: the view stops at the floor frame
  assert.ok(Math.abs(p.cy - homeFrame(f, p.w).floorCy) < 1e-9);
  p.drag(50000, 0, 1920); // far right: the view stops at the stage's start
  assert.ok(p.cx - 0.5 * p.w >= Math.min(f.launcher.cx - 0.5 * f.launcher.w, f.box.x0 - PLAN.edgeM) - 1e-9);
  p.drag(-500000, 0, 1920); // far left: at its end
  assert.ok(Math.abs(p.cx + 0.5 * p.w - (f.box.x1 + PLAN.edgeM)) < 1e-9);
});

test("keys pan with an ease in and out; Space (goHome) brings it back: one way each, no shake", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const p = planAt(f);
  const xs = [];
  for (let t = 0; t < 1; t += 1 / 60) {
    p.keys(1, 0, 1 / 60);
    xs.push(p.step(1 / 60).cx);
  }
  xs.push(...settle(p, 1.5).map((r) => r.cx));
  for (let k = 1; k < xs.length; k++) assert.ok(xs[k] >= xs[k - 1] - 1e-12, "the pan turned back");
  const far = p.cx;
  assert.ok(far - f.launcher.cx > 0.8 * PLAN.keyPanFrac * f.launcher.w, `${far}`);
  assert.equal(p.away, true);
  p.goHome();
  const back = settle(p, 1.5).map((r) => r.cx);
  for (let k = 1; k < back.length; k++) assert.ok(back[k] <= back[k - 1] + 1e-12, "the way back turned");
  assert.ok(Math.abs(p.cx - f.launcher.cx) < PLAN.awayM, "home in 1.5 s");
  assert.equal(p.away, false);
});

test("a press on Boop or the launcher aims; a press in open space pans", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const boop = [3.0, 0.6];
  const seat = [3.2, 0.3];
  const fr = f.launcher;
  assert.equal(pressAims([3.0, 0.6], [boop, seat], fr, 1920), true);
  assert.equal(pressAims([3.0 + 0.65, 0.6], [boop, seat], fr, 1920), true);
  assert.equal(pressAims([3.0, 0.6 + 1.2], [boop, seat], fr, 1920), false);
  assert.equal(pressAims([8, 2], [boop, seat], fr, 1920), false);
  // A view zoomed far out keeps the press area at PLAN.hitPx at least
  const wide = { ...fr, w: 60, h: 33.75 };
  assert.equal(pressAims([3.0 + 1.5, 0.6], [boop, seat], wide, 1920), true);
  // The canvas maps to Boop's plane through the view's own frame
  assert.deepEqual(frameAt(fr, 0.5, 0.5), [fr.cx, fr.cy]);
  assert.deepEqual(frameAt(fr, 0, 0), [fr.cx - 0.5 * fr.w, fr.cy + 0.5 * fr.h]);
});

test("a new window size keeps a view that is away (in its new limits); clear cuts back to the play view", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const p = planAt(f);
  p.drag(-960, 0, 1920);
  const x = p.cx;
  const f2 = stageFrames(WIDE, 3.2, 0, VIEW, 1500 / 1190, 0.085);
  p.setStage(f2);
  assert.equal(p.away, true);
  assert.ok(Math.abs(p.cx - x) < 1e-9);
  assert.ok(Math.abs(p.frame.h - (p.w * f2.launcher.h) / f2.launcher.w) < 1e-9);
  p.clear();
  p.setStage(f2);
  assert.equal(p.away, false);
  assert.deepEqual([p.cx, p.cy, p.w], [f2.launcher.cx, f2.launcher.cy, f2.launcher.w]);
  // A view at the play view stays on it when the window changes
  p.setStage(f);
  assert.deepEqual([p.cx, p.cy, p.w], [f.launcher.cx, f.launcher.cy, f.launcher.w]);
});

test("the zoom stays the player's: Back to Boop keeps it, the next run and the flight take it", () => {
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const p = planAt(f);
  p.zoom(3, 0.2, 0.3); // round a point left of the middle: the view goes right (away)
  settle(p);
  const w = p.gw; // the zoom he chose (the view eases to it)
  assert.ok(Math.abs(w - f.launcher.w * Math.pow(PLAN.wheelStep, 3)) < 1e-9);
  assert.equal(p.away, true);
  p.goHome(); // Space, "Back to Boop", a press on Boop
  settle(p);
  const H = homeFrame(f, w);
  assert.ok(Math.abs(p.w - w) < 1e-6 && Math.abs(p.cx - H.cx) < 1e-3 && Math.abs(p.cy - H.cy) < 1e-3);
  assert.equal(p.away, false, "the play view at his zoom is home");
  // The flight's width, and the next run (clear: a cut to the play view at the same zoom)
  assert.ok(Math.abs(p.widthFor(f) - w) < 1e-9);
  p.clear();
  p.setStage(f);
  assert.ok(Math.abs(p.w - w) < 1e-9 && Math.abs(p.cx - H.cx) < 1e-9 && Math.abs(p.cy - H.cy) < 1e-9);
  // A new window: the same zoom (the width over the play view's)
  const f2 = stageFrames(WIDE, 3.2, 0, VIEW, 1500 / 1190, 0.085);
  p.clear();
  p.setStage(f2);
  assert.ok(Math.abs(p.w / f2.launcher.w - w / f.launcher.w) < 1e-9);
});

test("the wheel during the aim zooms round Boop's seat: he keeps his place on the page at each step", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const p = planAt(f);
  const [ax, ay] = f.anchor;
  const at0 = onPage(f.launcher, ax, ay, 1920, 1080);
  for (const steps of [2, 3, -1, 4, -8]) {
    p.zoomHome(steps);
    for (let i = 0; i < 60; i++) {
      const fr = p.step(1 / 60);
      const at = onPage(fr, ax, ay, 1920, 1080);
      assert.ok(Math.hypot(at[0] - at0[0], at[1] - at0[1]) < 1e-6, `${steps}: ${at} vs ${at0}`);
      assert.equal(p.away, false);
    }
  }
  assert.ok(Math.abs(p.gw - f.launcher.w) < 1e-9, "back in to the play view, no closer");
  p.zoomHome(40);
  assert.ok(Math.abs(p.gw - planWMax(f)) < 1e-9, "out to the widest view, no further");
});

test("the release holds the zoom where it is: no zoom goes on, no jump of the scale", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  const p = planAt(f);
  p.zoomHome(3);
  p.step(1 / 60);
  p.step(1 / 60);
  const w = p.w;
  assert.ok(w > f.launcher.w && w < p.gw, "a zoom on its way");
  p.hold();
  assert.equal(p.gw, w);
  assert.ok(Math.abs(p.widthFor(f) - w) < 1e-9);
  for (const fr of settle(p, 0.5)) assert.ok(Math.abs(fr.w - w) < 1e-9);
  // The flight's target at the release is the play view at that width: the view does not move
  const H = homeFrame(f, w);
  const tgt = new ScrollTarget();
  const T = tgt.update([3.2 + 0, 0.67], [0, 0], 1 / 60, H, f.box, [], FOLLOW.g);
  assert.ok(Math.abs(T.x - H.cx) < 1e-9 && Math.abs(T.y - H.cy) < 1e-9, `${T.x} ${T.y} vs ${H.cx} ${H.cy}`);
});

test("the arrow keeps its size on the page in a wider view; the mark on Boop shows only in a wider view", () => {
  const seat = [3.2, 0.67];
  const a1 = aimArrow(seat, 30, 0.6, 12, 0.45, 0.2, 1);
  const a3 = aimArrow(seat, 30, 0.6, 12, 0.45, 0.2, 3);
  assert.ok(a3.lengthM > 2.7 * a1.lengthM && a3.lengthM < 3.1 * a1.lengthM, `${a1.lengthM} ${a3.lengthM}`);
  // The same first direction (the launch)
  const d = (a) => Math.atan2(a.pts[1][1] - a.pts[0][1], a.pts[1][0] - a.pts[0][0]);
  assert.ok(Math.abs(d(a3) - d(a1)) < 0.05);
  // The shaft is 3 times as wide (the same on the page)
  const width = (a) => {
    const s = arrowShape(a, 0).xy;
    return Math.hypot(s[0] - s[2], s[1] - s[3]);
  };
  assert.ok(Math.abs(width(a3) / width(a1) - 3) < 1e-6);
  assert.equal(aimArrow(seat, 30, 0.6, 12, 0.45, 0.2).scale, 1, "the play view: as before");
  assert.equal(boopMarkAlpha(1), 0);
  assert.equal(boopMarkAlpha(BOOP_MARK.fromZoom), 0);
  assert.equal(boopMarkAlpha(BOOP_MARK.fullZoom), 1);
  assert.equal(boopMarkAlpha(5), 1);
});

test("the height's dead band: a free target that swings back and forth turns the view's target at most once in turnHoldS", () => {
  // In the air at 3 m, his height wobbles 8 cm at 3 Hz (a tumble): the look-ahead's free target
  // swings between the floor frame and 2.8 m, past the whole band, six times a second. The held
  // target turns no sooner than FOLLOW.turnHoldS after its last turn (with no band: 18 turns in 3 s)
  const f = stageFrames(WIDE, 3.2, 0, VIEW, 16 / 9, TOP);
  const tgt = new ScrollTarget();
  tgt.reset([3.2, 3.0]);
  const w = 2 * Math.PI * 3;
  let dir = 0;
  let prevY = null;
  const turns = [];
  const swing = [Infinity, -Infinity];
  for (let i = 0; i < 240; i++) {
    const t = i / 60;
    const T = tgt.update([3.2 + 5 * t, 3.0 + 0.08 * Math.sin(w * t)], [5, 0.08 * w * Math.cos(w * t)], 1 / 60, f.launcher, f.box, [], FOLLOW.g);
    if (t < 1) continue; // it settles on him first
    swing[0] = Math.min(swing[0], tgt.yFree);
    swing[1] = Math.max(swing[1], tgt.yFree);
    if (prevY != null && Math.abs(T.y - prevY) > 1e-9) {
      const d = Math.sign(T.y - prevY);
      if (dir && d !== dir) turns.push(t);
      dir = d;
    }
    prevY = T.y;
  }
  assert.ok(swing[1] - swing[0] > 0.3, `the free target swings ${(swing[1] - swing[0]).toFixed(3)} m`);
  // The proof's shake is two turns within 0.4 s (tests/e2e/range_page_proof.py camera_check)
  for (let k = 1; k < turns.length; k++) {
    assert.ok(turns[k] - turns[k - 1] >= 0.4, `turns at ${turns.map((x) => x.toFixed(2))}`);
  }
  assert.ok(FOLLOW.turnHoldS >= 0.4);
});

test("endless follow passes 2000 m with no clamp, shake or zoom, and long courses fit their first target (the start is capped)", () => {
  const viaduct = {
    key: "viaduct",
    size: [165, 26],
    launch: [0, 5],
    start_target: [58.5, 67.5, 0, 12],
    endless: false,
    pieces: [{ id: 1, key: "bricks", kind: "barrier", pos: [120, 5.5], angle: Math.PI / 2, length: 11, r: 0.12, params: { need_n: 1900 } }],
  };
  const field = {
    key: "field",
    size: [2000, 32],
    launch: [0, 5],
    start_target: [39.0, 46.5, 0, 12],
    endless: true,
    pieces: [],
  };
  for (const lv of [viaduct, field]) {
    const f = stageFrames(lv, 3.2, 0, VIEW, 16 / 9, 105 / 1080);
    assert.ok(f.goal, `${lv.key}: start target`);
    assert.ok(f.fit > 1.5 && f.fit * f.launcher.w <= planWMax(f) + 1e-9, `${lv.key}: the goal's zoom ${f.fit}`);
    assert.ok(f.goalHidden && f.start === START.capZoom, `${lv.key}: the start is capped (${f.start})`);
    const fr = homeFrame(f, f.fit * f.launcher.w);
    const X = Math.min(f.goal.x1, f.goal.x0 + START.seenM);
    assert.ok(fr.cx + 0.5 * fr.w - X >= START.marginFrac * fr.w - 1e-9, `${lv.key}: target in the fit view with margin`);
    // Boop's seat stays at LAUNCHER_FRAC from left edge
    assert.ok(Math.abs((f.anchor[0] - (fr.cx - 0.5 * fr.w)) / fr.w - LAUNCHER_FRAC) < 1e-6, `${lv.key}: launcher frac`);
  }
  const ff = stageFrames(field, 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  assert.equal(ff.box.endless, true);
  assert.ok(planWMax(ff) < 400, `endless planWMax stays bounded: ${planWMax(ff)}`);
  const tgt = new ScrollTarget();
  const cam = new ScrollCamera();
  const H = homeFrame(ff, ff.start * ff.launcher.w);
  cam.cut(H);
  tgt.reset([3.2, 5.4]);
  // Fly past 2500 m on endless Open Field: target and camera follow freely past 2000 m without clamping
  const tFar = tgt.update([2500, 6.0], [22, 0], 1 / 60, H, ff.box, [], FOLLOW.g);
  assert.ok(tFar.x > 2500, `endless target must follow past 2000 m, got ${tFar.x}`);
  // Step camera across a long 2500 m cruise (keeping player zoom fixed)
  tgt.reset([2100, 6.0]);
  cam.cut({ ...H, cx: 2100 });
  for (let i = 0; i < 600; i++) {
    const x = 2100 + 25 * (i / 60);
    const T = tgt.update([x, 6.0], [25, 0], 1 / 60, H, ff.box, [], FOLLOW.g);
    cam.step(T, 1 / 60, { x, y: 6.0, vx: 25, vy: 0, ay: 0, floorY: 0.08, minCy: H.floorCy });
    assert.equal(cam.w, H.w, "endless flight never zooms");
  }
  assert.ok(cam.cx > 2300, `camera followed past 2300 m: ${cam.cx}`);
});

test("long courses: Boop is the star (stage 1's zoom at most, the floor low in the flight, a smooth lead)", () => {
  const viaduct = { key: "viaduct", size: [165, 26], launch: [0, 5], start_target: [58.5, 67.5, 0, 12], course_map: true, pieces: [] };
  const field = { key: "field", size: [2000, 32], launch: [0, 5], start_target: [39, 46.5, 0, 12], endless: true, course_map: true, pieces: [] };
  assert.equal(isLongRow(viaduct), true);
  assert.equal(isLongRow(STAGES[0]), false);
  for (const [W, H, tf] of [[1920, 1080, 105 / 1080], [1500, 1190, 0.085], [1280, 720, TOP]]) {
    const s1 = stageFrames(STAGES[0], 3.2, 0, VIEW, W / H, tf);
    for (const lv of [viaduct, field]) {
      const tag = `${lv.key} ${W}x${H}`;
      const raw = stageFrames(lv, 3.2, 0, VIEW, W / H, tf).fit;
      const f = longFrames(stageFrames(lv, 3.2, 0, VIEW, W / H, tf), s1);
      assert.equal(f.long, true);
      // Boop at least as large as on stage 1 (before: 98 m and 67 m wide at 1920x1080)
      assert.ok(f.start <= s1.start + 1e-12 && f.start >= 1, `${tag}: ${f.start} over stage 1's ${s1.start}`);
      assert.ok(raw > 5 * f.start, `${tag}: the goal's zoom ${raw} is not the start`);
      // The seat keeps its place on the page: a full pull keeps its room
      const at0 = onPage(f.launcher, f.anchor[0], f.anchor[1], W, H);
      const at = onPage(homeFrame(f, f.start * f.launcher.w), f.anchor[0], f.anchor[1], W, H);
      assert.ok(Math.hypot(at[0] - at0[0], at[1] - at0[1]) < 1e-6, tag);
      // The flight's floor: LONG.floorFrac of the height over the bottom, never higher than the play view's
      const home = homeFrame(f, f.start * f.launcher.w);
      const fl = longFlightHome(home, f.box);
      const floorUp = (f.box.y0 - (fl.floorCy - 0.5 * fl.h)) / fl.h;
      assert.ok(Math.abs(floorUp - LONG.floorFrac) < 1e-9 || fl.floorCy === home.floorCy, `${tag}: floor at ${floorUp}`);
      assert.ok(fl.floorCy >= home.floorCy && fl.w === home.w && fl.h === home.h, `${tag}: no zoom`);
    }
    // No ref (no hello yet): the frames stay as they are
    const g = longFrames(stageFrames(field, 3.2, 0, VIEW, W / H, tf), null);
    assert.ok(g.long && g.start > 1.5);
  }
  // A steady flight at 25 m/s: Boop at about a sixth of the width (a lead of a share of it), the lead
  // eases in from the release (no jump of the target), and the view never zooms
  const s1 = stageFrames(STAGES[0], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const f = longFrames(stageFrames(field, 3.2, 0, VIEW, 16 / 9, 105 / 1080), s1);
  const home = longFlightHome(homeFrame(f, f.start * f.launcher.w), f.box);
  const tgt = new ScrollTarget();
  tgt.leadCfg = LONG;
  const cam = new ScrollCamera();
  cam.cut(home);
  tgt.reset([3.2, 5.4]);
  let prevOff = NaN;
  let maxJump = 0;
  let maxA = 0;
  let prevAx = 0;
  let maxDa = 0;
  const dt = 1 / 60;
  for (let i = 0; i < 300; i++) {
    const x = 3.2 + 25 * i * dt;
    const T = tgt.update([x, 1.2], [25, 0], dt, home, f.box, [], FOLLOW.g);
    const off = T.x - x; // the target's place over his: the lead and the aim
    if (Number.isFinite(prevOff)) maxJump = Math.max(maxJump, Math.abs(off - prevOff));
    prevOff = off;
    cam.step(T, dt, { x, y: 1.2, vx: 25, vy: 0, ay: 0, floorY: f.box.y0 + 0.08, minCy: home.floorCy, catchUp: true });
    maxA = Math.max(maxA, Math.abs(cam.ax));
    maxDa = Math.max(maxDa, Math.abs(cam.ax - prevAx));
    prevAx = cam.ax;
    assert.equal(cam.w, home.w);
  }
  const lead = clamp(LONG.perMps * 25, 0, LONG.maxFrac * home.w);
  const frac = (3.2 + 25 * 299 * dt - (cam.cx - 0.5 * cam.w)) / cam.w;
  assert.ok(Math.abs(frac - (FOLLOW.aimFracX - lead / home.w)) < 0.03, `Boop at ${frac.toFixed(3)} of the width`);
  assert.ok(frac > 0.1 && frac < 0.22, `${frac}`);
  assert.ok(maxJump < 0.1, `the lead moved the target ${maxJump} m in one frame`);
  assert.ok(maxA <= FOLLOW.accelMax + 1e-9, `${maxA}`);
  // A launch from the Viaduct's pier at 28 m/s, 24 deg: the view loses about 2 m as it speeds up, and
  // catches up within about a second (the guard lets the follow go to its target), with no turn
  {
    const via = { key: "viaduct", size: [165, 26], launch: [0, 5], start_target: [58.5, 67.5, 0, 12], course_map: true, pieces: [] };
    const fv = longFrames(stageFrames(via, 3.2, 0, VIEW, 16 / 9, 105 / 1080), s1);
    const h0 = homeFrame(fv, fv.start * fv.launcher.w);
    const hv = longFlightHome(h0, fv.box);
    for (const catchUp of [true, false]) {
      const tg = new ScrollTarget();
      tg.leadCfg = LONG;
      const cm = new ScrollCamera();
      cm.cut(h0);
      let [x, y] = fv.anchor;
      const a = (24 * Math.PI) / 180;
      let vx = 28 * Math.cos(a);
      let vy = 28 * Math.sin(a);
      tg.reset([x, y]);
      const rows = [];
      let fracAt = NaN;
      for (let i = 0; i <= 150; i++) {
        const T = tg.update([x, y], [vx, vy], dt, hv, fv.box, [], FOLLOW.g);
        cm.step(T, dt, { x, y, vx, vy, ay: -FOLLOW.g, floorY: fv.box.y0 + 0.08, minCy: hv.floorCy, catchUp });
        rows.push({ vx: cm.vx });
        if (i === 72) fracAt = (x - (cm.cx - 0.5 * cm.w)) / cm.w;
        x += vx * dt;
        vy -= FOLLOW.g * dt;
        y += vy * dt;
      }
      if (catchUp) {
        assert.ok(fracAt < 0.24, `1.2 s after the launch Boop is at ${fracAt.toFixed(3)} of the width`);
        assert.ok(rows.every((r) => r.vx >= 0), "the view never turns back");
      } else assert.ok(fracAt > 0.3, `without the catch-up he stays back: ${fracAt.toFixed(3)}`);
    }
  }
  // A fan's updraft: he rises at a steady 6 m/s (no fall). The height's follow takes his own fall (none),
  // so he stays in the middle band of the play space, not on the top edge (with g: about 1 m behind)
  {
    const tops = {};
    for (const long of [true, false]) {
      const tg = new ScrollTarget();
      tg.leadCfg = long ? LONG : null;
      const cm = new ScrollCamera();
      cm.cut(home);
      let x = 3.2 + 40;
      let y = 2.5;
      tg.reset([x, y]);
      cm.cut({ ...home, cx: x + 0.25 * home.w });
      let top = 0;
      for (let i = 0; i < 180; i++) {
        const vy = i < 30 ? 0.2 * i : 6 + 3 * Math.max(0, (i - 60) / 60); // then lifting faster (3 m/s^2)
        const T = tg.update([x, y], [20, vy], dt, home, f.box, [], FOLLOW.g);
        cm.step(T, dt, { x, y, vx: 20, vy, ay: -(long ? tg.gEff : FOLLOW.g), floorY: f.box.y0 + 0.08, minCy: home.floorCy, catchUp: long });
        const play = cm.h - cm.topM;
        if (i > 60) top = Math.max(top, (y - (cm.cy - 0.5 * cm.h)) / play);
        x += 20 * dt;
        y += vy * dt;
      }
      tops[long] = top;
    }
    assert.ok(tops.true <= FOLLOW.bandHigh + 0.04, `in the updraft Boop reaches ${tops.true.toFixed(3)} of the play space`);
    assert.ok(tops.true < tops.false - 0.05, `the measured fall keeps him lower: ${tops.true.toFixed(3)} against ${tops.false.toFixed(3)}`);
  }
  // No ref: the short stages keep FOLLOW's lead
  const t2 = new ScrollTarget();
  t2.reset([0, 1]);
  let T2;
  for (let i = 0; i < 120; i++) T2 = t2.update([25 * i * dt, 1], [25, 0], dt, home, f.box, [], FOLLOW.g);
  assert.ok(Math.abs(T2.x - 25 * 119 * dt - ((0.5 - FOLLOW.aimFracX) * home.w + FOLLOW.leadMaxM)) < 1e-6);
});

test("long courses: after the run the view settles on Boop at rest, smooth, in the middle of the page", () => {
  const s1 = stageFrames(STAGES[0], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const via = { key: "viaduct", size: [165, 26], launch: [0, 5], start_target: [58.5, 67.5, 0, 12], course_map: true, pieces: [] };
  const f = longFrames(stageFrames(via, 3.2, 0, VIEW, 16 / 9, 105 / 1080), s1);
  const home = longFlightHome(homeFrame(f, f.start * f.launcher.w), f.box);
  // The view as the run ends: Boop (at rest, on the floor) at 0.18 of the width, on the flight's floor frame
  const bx = 40;
  const by = 0.18;
  const cam = new ScrollCamera();
  cam.cut({ ...home, cx: bx + (0.5 - 0.18) * home.w, cy: home.floorCy });
  cam.vx = 1.5; // still drifting with his last slide
  const st = new RestSettle();
  let prevX = cam.cx;
  let back = 0;
  let maxA = 0;
  let prevA = 0;
  let prevAy = 0;
  let maxDa = 0;
  const dt = 1 / 60;
  // As the page does: the path while it runs, then the follow's spring on its end
  for (let t = 0; t < 3; t += dt) {
    const wasDone = st.done;
    const p = st.update({ x: bx, y: by + 0.01 * Math.sin(40 * t) }, cam, dt, home.h);
    if (!wasDone) cam.place(p);
    else cam.step({ x: p.cx, y: p.cy, vx: 0, vy: 0, ay: 0 }, dt, { x: bx, y: by, vx: 0, vy: 0, ay: 0, floorY: f.box.y0 + 0.08, minCy: Math.min(home.floorCy, p.cy) });
    if (cam.cx > prevX + 1e-9 && t > 0.3) back += cam.cx - prevX; // one way after the first moment
    prevX = cam.cx;
    maxA = Math.max(maxA, Math.hypot(cam.ax, cam.ay));
    maxDa = Math.max(maxDa, Math.hypot(cam.ax - prevA, cam.ay - prevAy));
    prevA = cam.ax;
    prevAy = cam.ay;
    assert.equal(cam.w, home.w, "no zoom");
  }
  const u = (bx - (cam.cx - 0.5 * cam.w)) / cam.w;
  const v = (by - (cam.cy - 0.5 * cam.h)) / cam.h;
  assert.ok(Math.abs(u - 0.5) < 0.02, `Boop at ${u.toFixed(3)} of the width`);
  assert.ok(Math.abs(v - LONG.restFrac) < 0.02, `Boop at ${v.toFixed(3)} of the height`);
  assert.ok(back < 0.02, `the view turned back ${back} m`);
  assert.ok(maxA < 0.5 * FOLLOW.accelMax, `a gentle settle: ${maxA} m/s^2`);
  assert.ok(maxDa < 3, `no jerk: ${maxDa} m/s^2 in one frame`);
  // The path goes on from the view's place, speed and acceleration, and ends on him at rest
  const s2 = new RestSettle();
  const a = s2.update({ x: 10, y: 1 }, { cx: 14, cy: 3, vx: 1.5, vy: -0.4, ax: 2, ay: 0 }, 0, 6);
  assert.ok(Math.abs(a.cx - 14) < 1e-9 && Math.abs(a.cy - 3) < 1e-9 && Math.abs(a.vx - 1.5) < 1e-9 && Math.abs(a.vy + 0.4) < 1e-9);
  assert.ok(Math.abs(a.ax - 2) < 1e-9 && Math.abs(a.ay) < 1e-9);
  let z;
  for (let t = 0; t < LONG.settleS + 0.5; t += dt) z = s2.update({ x: 10, y: 1 }, { cx: 0, cy: 0 }, dt, 6);
  assert.ok(z.done && s2.done && Math.abs(z.cx - 10) < 1e-6 && Math.abs(z.cy - (1 + (0.5 - LONG.restFrac) * 6)) < 1e-6);
  assert.ok(Math.abs(z.vx) < 1e-9 && Math.abs(z.ax) < 1e-9);
  // The curve's own speed and acceleration agree with its place (finite differences)
  for (const u of [0.1, 0.37, 0.8]) {
    const k = 1e-5;
    const [x0, v0, a0] = quinticTo(2, -1, 3, 7, u, 1.2);
    const [x1, v1] = quinticTo(2, -1, 3, 7, u + k, 1.2);
    assert.ok(Math.abs((x1 - x0) / (k * 1.2) - v0) < 1e-3 && Math.abs((v1 - v0) / (k * 1.2) - a0) < 1e-2, `${u}`);
  }
});

test("the Field's bar and card tell one distance, and a hurt run sets no best", () => {
  // Before the launch: 0, and the best
  assert.deepEqual(fieldBar({ phase: "room", runMax: 50, lastDistM: 30, bestM: 120, hurt: false }), { d: 0, b: 120 });
  // In a whole flight the best rises with him; in a hurt one it holds
  assert.deepEqual(fieldBar({ phase: "flight", runMax: 140, bestM: 120, hurt: false }), { d: 140, b: 140 });
  assert.deepEqual(fieldBar({ phase: "flight", runMax: 140, bestM: 120, hurt: true }), { d: 140, b: 120 });
  // After the run: the run's own distance (the card's), not where the body drifts to
  assert.deepEqual(fieldBar({ phase: "tally", runMax: 88, lastDistM: 88.4, bestM: 60, hurt: true }), { d: 88.4, b: 60 });
  assert.deepEqual(fieldBar({ phase: "tally", runMax: 90, lastDistM: 88.4, bestM: 88.4, hurt: false }), { d: 88.4, b: 88.4 });
  // No last run yet: the flight's farthest point
  assert.deepEqual(fieldBar({ phase: "tally", runMax: 33, lastDistM: NaN, bestM: 0, hurt: false }), { d: 33, b: 33 });
});

test("3D sling pouch, twin-post fork, depth bands, and cannon rig frames match collider contract", () => {
  const f0 = slingRigFrame(SEAT, 30, 0, 0.6);
  const f1 = slingRigFrame(SEAT, 45, 1, 0.6);
  // Twin-post depth fork straddles +/- Z cleanly forward of rest pouch
  assert.equal(f0.tips.length, 2);
  assert.ok(f0.tips[0][2] < -0.2 && f0.tips[1][2] > 0.2);
  assert.equal(f0.tips[0][2], -f0.tips[1][2]);
  assert.ok(f0.tips[0][0] > 0.1);
  // Orthonormal local frame
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  assert.ok(Math.abs(dot(f1.eu, f1.ev)) < 1e-9);
  assert.ok(Math.abs(Math.hypot(f1.eu[0], f1.eu[1]) - 1) < 1e-9);
  // Pouch deepens and cinches with pull, inner cup bows backward (-u) at centre and wraps forward (+u) at rims
  const p0 = pouchParamsAt(SEAT, 0);
  const p1 = pouchParamsAt(SEAT, 1);
  assert.ok(p1.sag > p0.sag && p1.cz > p0.cz);
  const uCenter = pouchInnerU(0, 0, p1).u;
  const uRim = pouchInnerU(0, p1.w_z, p1).u;
  assert.ok(uCenter < 0 && uRim > uCenter);
  // Lugs straddle depth symmetrically and band curve endpoints lock strictly to tip and lug
  assert.ok(f1.lugs[0][2] < -0.1 && f1.lugs[1][2] > 0.1);
  const pts = bandCurvePoints(f1.tips[0], f1.lugs[0], { nSegs: 12, sagM: 0.03, whipAmp: 0.02, whipPhase: 1 });
  assert.equal(pts.length, 13);
  const dist3 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  assert.ok(dist3(pts[0], f1.tips[0]) < 1e-12);
  assert.ok(dist3(pts[12], f1.lugs[0]) < 1e-12);
  // Cannon piston plate sits exactly plate_off behind seatR and coil stays positive length behind plate
  const c0 = cannonRigFrame(SEAT, 10, 0, 0.3);
  const c1 = cannonRigFrame(SEAT, 10, 1, 0.3);
  assert.ok(Math.abs(c0.plateX - (c0.seatR - CANNON_RIG.plate_off)) < 1e-9);
  assert.ok(Math.abs(c1.plateX - (c0.plateX - 0.3)) < 1e-9);
  assert.ok(c1.coilEnd > c1.coilStart);
});

// ---- The pan left and right, and the aim gauge (range_pan.js, range_gauge.js), 2026-12-08 ----------

test("the planning view's edge tabs: one shows on each side with more stage to see, none past the stage's ends", () => {
  for (const [lv, key] of [[STAGES[0], "s1"], [STAGES[5], "s6"]]) {
    const f = stageFrames(lv, 3.2, 0, VIEW, 16 / 9, 105 / 1080);
    const p = new PlanView();
    p.open();
    p.setStage(f);
    settle(p, 0.1);
    const e0 = planEdges(p);
    const [x0, x1] = p.limits(p.w);
    assert.equal(e0.right, p.cx < x1 - PAN_TAB.moreFrac * p.w, `${key}: right at the start`);
    assert.equal(e0.left, p.cx > x0 + PAN_TAB.moreFrac * p.w, `${key}: left at the start`);
    // Hold right to the stage's end: no more stage right, some left
    for (let t = 0; t < 20 && planEdges(p).right; t += 1 / 60) {
      p.keys(1, 0, 1 / 60);
      p.step(1 / 60);
    }
    settle(p);
    const e1 = planEdges(p);
    assert.ok(!e1.right, `${key}: no right tab at the stage's end`);
    if (x1 - x0 > PAN_TAB.moreFrac * p.w) assert.ok(e1.left, `${key}: a left tab once the view has moved right`);
    // Hold left to the start: no more stage left
    for (let t = 0; t < 20 && planEdges(p).left; t += 1 / 60) {
      p.keys(-1, 0, 1 / 60);
      p.step(1 / 60);
    }
    settle(p);
    assert.ok(!planEdges(p).left, `${key}: no left tab at the stage's start`);
  }
  // Stage 6 (36 m long) has more stage to the right at its start view
  const f6 = stageFrames(STAGES[5], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const p6 = new PlanView();
  p6.open();
  p6.setStage(f6);
  assert.ok(planEdges(p6).right, "s6: a right tab at the start view");
});

test("a toy in the hand: the plan view eases down to the track where the play view is over it, and never up", () => {
  // Stage 6: the launcher is on a tower and the play view shows no track (the floor frame is lower)
  const f6 = stageFrames(STAGES[5], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const p = new PlanView();
  p.open();
  p.setStage(f6);
  const H = homeFrame(f6, p.gw);
  assert.ok(H.floorCy < H.cy - 1, "s6: the floor frame is more than 1 m under the play view");
  p.toFloor();
  assert.ok(Math.abs(p.gy - H.floorCy) < 1e-9 && p.gx === H.cx && p.gw === H.w, "the goal is the floor frame: no side move, no zoom");
  let last = p.cy;
  for (let i = 0; i < 240; i++) {
    p.step(1 / 60);
    assert.ok(p.cy <= last + 1e-9 && p.cy >= H.floorCy - 1e-6, "it eases down with no overshoot");
    last = p.cy;
  }
  assert.ok(Math.abs(p.cy - H.floorCy) < 1e-3 && p.away, "it rests on the floor frame, and Back to Boop shows");
  p.goHome();
  for (let i = 0; i < 240; i++) p.step(1 / 60);
  assert.ok(!p.away, "Back to Boop is the way back");
  // Stage 1: the play view is the floor frame. A toy in the hand moves nothing
  const f1 = stageFrames(STAGES[0], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const q = new PlanView();
  q.open();
  q.setStage(f1);
  const gy = q.gy;
  q.toFloor();
  assert.equal(q.gy, gy);
  // A view that the player put under the floor frame's height stays (never up)
  p.toFloor();
  for (let i = 0; i < 240; i++) p.step(1 / 60);
  const low = p.gy;
  p.toFloor();
  assert.equal(p.gy, low);
});

test("the look after the run: only the player moves it, it eases with no overshoot, stays over the stage, and comes back", () => {
  const f = stageFrames(STAGES[5], 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const H = homeFrame(f, f.launcher.w);
  const base = { cx: 14, cy: H.cy, w: H.w, h: H.h, topM: H.topM }; // where the flight camera stopped
  const L = new LookPan();
  assert.equal(L.step(1 / 60), null, "no base: no look");
  L.setBase(base);
  assert.ok(!L.active && !L.away(f.launcher.w), "a base alone is no look");
  const still = L.step(1 / 60);
  assert.ok(Math.abs(still.cx - base.cx) < 1e-12 && Math.abs(still.cy - base.cy) < 1e-12, "no input: the frame stays");
  // Hold right for 1 s: the view moves right at PLAN.keyPanFrac view widths a second, eased
  const xs = [];
  for (let t = 0; t < 1; t += 1 / 60) {
    L.keys(1, 0, 1 / 60, f.box, H.floorCy);
    xs.push(L.step(1 / 60));
  }
  for (let i = 1; i < xs.length; i++) {
    assert.ok(xs[i].cx >= xs[i - 1].cx - 1e-12, "right only while right is held");
    assert.ok(xs[i].w === base.w && xs[i].h === base.h, "never a zoom");
  }
  assert.ok(L.active && L.away(f.launcher.w));
  // Let go: it settles at its goal with no overshoot
  const goal = L.gx;
  for (let t = 0; t < 2; t += 1 / 60) {
    const fr = L.step(1 / 60);
    assert.ok(fr.cx <= base.cx + goal + 1e-9, "no overshoot");
  }
  assert.ok(Math.abs(L.ox - goal) < 1e-3);
  // The stage's end holds it
  for (let t = 0; t < 30; t += 1 / 60) {
    L.keys(1, 0, 1 / 60, f.box, H.floorCy);
    L.step(1 / 60);
  }
  const [, x1] = L.limits(f.box, H.floorCy);
  assert.ok(Math.abs(L.gx - x1) < 1e-9 && base.cx + x1 + 0.5 * base.w <= f.box.x1 + PLAN.edgeM + 1e-9, "the view stays over the stage");
  assert.ok(!L.edges(f.box, H.floorCy).right && L.edges(f.box, H.floorCy).left);
  // A drag: the stage stays under the pointer (192 px on a 1920 px page: a tenth of the width)
  L.drag(192, 0, 1920, f.box, H.floorCy);
  assert.ok(Math.abs(L.ox - (x1 - 0.1 * base.w)) < 1e-9);
  // Back to Boop: home, no overshoot, then no look (the follow goes on)
  L.home();
  let prev = L.ox;
  for (let t = 0; t < 3; t += 1 / 60) {
    L.step(1 / 60);
    assert.ok(L.ox <= prev + 1e-12 && L.ox >= -1e-9, "back with no overshoot");
    prev = L.ox;
  }
  assert.ok(!L.active && !L.away(f.launcher.w) && L.ox === 0);
  // A new base only when the look is at home
  L.keys(-1, 0, 0.2, f.box, H.floorCy);
  L.step(1 / 60);
  L.setBase({ ...base, cx: 20 });
  assert.equal(L.base.cx, 14, "the base holds while the look is away");
  L.reset();
  assert.equal(L.base, null);
});

test("the aim gauge: the same size on the page at every zoom, its needle at the aim's angle, its meter at the pull, the last shot's ghost on both", () => {
  // Page pixels only: no zoom in its input
  assert.equal(gaugeRadius(1920, 1080), GAUGE.rPageFrac * 1080);
  assert.equal(gaugeRadius(1500, 1190), GAUGE.rPageFrac * 1500 * (9 / 16));
  assert.equal(gaugeRadius(800, 450), GAUGE.rMinPx);
  const sling = [0, 85];
  const cannon = [-30, 45];
  for (const [rng, lo, nTicks] of [[sling, 0, 7], [cannon, -30, 9]]) {
    for (const ang of [rng[0], 20, rng[1]]) {
      for (const pull of [0.05, 0.5, 1]) {
        const ghost = { angleDeg: 33, pull: 0.7, colour: "#16a34a" };
        const G = gaugeGeom({ cx: 600, cy: 700, pageW: 1920, pageH: 1080, range: rng, angleDeg: ang, pull, pullMin: 0.08, ghost });
        assert.equal(G.lo, lo);
        assert.equal(G.hi, 90, "the arc ends straight up");
        assert.equal(G.ticks.length, nTicks);
        assert.deepEqual(G.own, [Math.max(lo, rng[0]), rng[1]]);
        const [[ax, ay], [bx, by]] = G.needle;
        const dirDeg = (Math.atan2(-(by - ay), bx - ax) * 180) / Math.PI;
        assert.ok(Math.abs(dirDeg - ang) < 1e-9, `needle ${dirDeg} vs ${ang}`);
        const share = (G.meter.yBot - G.meter.fillY) / (G.meter.yBot - G.meter.yTop);
        assert.ok(Math.abs(share - pull) < 1e-9, "the meter fills with the pull");
        assert.equal(G.ok, pull >= 0.08);
        assert.ok(G.meter.minY < G.meter.yBot && G.meter.minY > G.meter.yTop, "the weak share is marked");
        // The meter stands behind Boop (left of the dial), over the hand's path
        assert.ok(G.meter.x < G.cx - G.R);
        const [[gx, gy], [hx, hy]] = G.ghost.mark;
        assert.ok(Math.abs((Math.atan2(-(hy - gy), hx - gx) * 180) / Math.PI - 33) < 1e-9);
        assert.ok(Math.abs((G.meter.yBot - G.ghost.y) / (G.meter.yBot - G.meter.yTop) - 0.7) < 1e-9);
      }
    }
  }
  // A launcher panned off the page during the aim: the gauge stays whole in the page, under its top band
  for (const [x, y] of [[-100, 585], [2100, 585], [600, 40], [600, 1200]]) {
    const G = gaugeGeom({ cx: x, cy: y, pageW: 1920, pageH: 1080, topPx: 105, range: [-30, 45], angleDeg: 0, pull: 0.5, pullMin: 0.08, ghost: { angleDeg: 0, pull: 0.5 } });
    const E = GAUGE.extent;
    assert.ok(G.pinned, `${x}, ${y}: pinned`);
    assert.ok(G.meter.x - G.meter.w / 2 - 2 * GAUGE.ghostHalfPx >= GAUGE.edgePx, "clear of the left tab");
    assert.ok(G.cx + E.right * G.R <= 1920 - GAUGE.edgePx + 1e-9 && G.cy - E.up * G.R >= 105 && G.cy + E.down * G.R <= 1080);
    assert.ok(Math.min(...G.ghost.notch.map((p) => p[0])) >= GAUGE.edgePx && Math.max(...G.ghost.notch.map((p) => p[0])) <= 1920 - GAUGE.edgePx);
  }
  assert.equal(gaugeGeom({ cx: 600, cy: 585, pageW: 1920, pageH: 1080, topPx: 105, range: [0, 85], angleDeg: 0, pull: 0, pullMin: 0.08 }).pinned, false);
  // No ghost: no marks
  assert.equal(gaugeGeom({ cx: 0, cy: 0, pageW: 1920, pageH: 1080, range: sling, angleDeg: 30, pull: 0.5, pullMin: 0.08, ghost: null }).ghost, null);
  // The gauge reads the aim of a drag: the same angle and pull as aimFromDrag (what the arrow draws and the server launches)
  const full = dragFullPx(1920, 1080);
  for (const [dx, dy] of [[-200, -120], [-60, -300], [-380, 0]]) {
    const a = aimFromDrag(dx, dy, full, sling, 0.08);
    const G = gaugeGeom({ cx: 0, cy: 0, pageW: 1920, pageH: 1080, range: sling, angleDeg: a.angleDeg, pull: a.pull, pullMin: 0.08 });
    assert.equal(G.angleDeg, a.angleDeg);
    assert.equal(G.pull, a.pull);
  }
  // The top bar's numbers and the fill's warmth (white to a full pull's warm colour)
  assert.deepEqual(aimNumbers(41.6, 0.734), { deg: 42, pct: 73 });
  assert.equal(fillColour(0.5), "rgb(255,244,220)"); // chalk (range_look/ui_css.js)
  assert.equal(fillColour(1), "rgb(246,150,46)");
});

test("the gauge's hurt zone: the server's zone at the aim's angle, on the meter, in the fill's colour and in the danger level", () => {
  // SCENE.range.kit.launch_zone[launcher] (server/range_launch.py): the zone at three measured angles
  const zone = { risk: 0.6, hurt: 0.8, part: "torso", safe_mps: 20.8, whole: false, angles: [[-30, 0.6, 0.8], [10, 0.62, 0.82], [45, 0.7, 0.9]] };
  // At a measured angle: its own numbers. Between two: a straight line. Past the ends: the end's
  assert.deepEqual(zoneAt(zone, 10), { risk: 0.62, hurt: 0.82 });
  const mid = zoneAt(zone, 27.5);
  assert.ok(Math.abs(mid.risk - 0.66) < 1e-9 && Math.abs(mid.hurt - 0.86) < 1e-9);
  assert.deepEqual(zoneAt(zone, -45), { risk: 0.6, hurt: 0.8 });
  assert.deepEqual(zoneAt(zone, 80), { risk: 0.7, hurt: 0.9 });
  assert.deepEqual(zoneAt({ risk: 0.5, hurt: 0.75 }, 30), { risk: 0.5, hurt: 0.75 }, "no angles: the zone's own numbers");
  assert.equal(zoneAt(null, 10), null);
  assert.equal(zoneAt({}, 10), null);
  // The danger: none under the risk part, rising over it, whole in the hurt zone
  assert.deepEqual(dangerAt(zone, 10, 0.5), { level: 0, state: "safe" });
  const risk = dangerAt(zone, 10, 0.72);
  assert.equal(risk.state, "risk");
  assert.ok(Math.abs(risk.level - 0.5) < 1e-9);
  assert.deepEqual(dangerAt(zone, 10, 0.82), { level: 1, state: "hurt" });
  assert.deepEqual(dangerAt(zone, 10, 1), { level: 1, state: "hurt" });
  assert.equal(dangerAt(null, 10, 1), null);
  // A launcher that leaves him whole at a full pull (hurt 1): no hurt state, also at the top
  const whole = { risk: 0.9, hurt: 1, whole: true, angles: [[0, 0.9, 1], [45, 0.9, 1]] };
  assert.equal(dangerAt(whole, 20, 1).state, "risk");
  assert.deepEqual(dangerAt({ risk: 1, hurt: 1 }, 20, 0.99), { level: 0, state: "safe" });
  // On the meter: the risk part from riskY up to hurtY, the hurt zone from hurtY to the top
  const g = (pull, z = zone) => gaugeGeom({ cx: 600, cy: 700, pageW: 1920, pageH: 1080, range: [-30, 45], angleDeg: 10, pull, pullMin: 0.08, zone: z });
  const G = g(0.7);
  const span = G.meter.yBot - G.meter.yTop;
  assert.ok(Math.abs(G.meter.riskY - (G.meter.yBot - 0.62 * span)) < 1e-9);
  assert.ok(Math.abs(G.meter.hurtY - (G.meter.yBot - 0.82 * span)) < 1e-9);
  assert.ok(G.meter.yTop < G.meter.hurtY && G.meter.hurtY < G.meter.riskY && G.meter.riskY < G.meter.yBot);
  assert.equal(G.zone.state, "risk");
  assert.equal(g(0.9).zone.state, "hurt");
  assert.equal(g(0.3).zone.state, "safe");
  assert.equal(g(1, whole).meter.hurtY, null, "no hurt zone on a launcher that leaves him whole");
  assert.ok(g(1, whole).meter.riskY != null);
  assert.equal(g(0.5, null).zone, null);
  assert.equal(g(0.5, null).meter.riskY, null);
  // Body gear moves the zone up the meter, a stronger launcher moves it down (the server's numbers)
  const geared = { ...zone, angles: [[-30, 0.8, 0.95], [10, 0.8, 0.96], [45, 0.82, 0.97]] };
  assert.ok(g(0.5, geared).meter.hurtY < G.meter.hurtY);
  // The fill: chalk under the zone, warm in the risk part, the hurt colour in the hurt zone
  assert.equal(fillColour(0.5, dangerAt(zone, 10, 0.5)), "rgb(255,244,220)");
  assert.equal(fillColour(0.9, dangerAt(zone, 10, 0.9)), "rgb(207,74,47)");
  assert.notEqual(fillColour(0.72, risk), "rgb(255,244,220)");
  assert.equal(fillColour(0.95, dangerAt({ risk: 1, hurt: 1 }, 10, 0.95)), "rgb(255,244,220)", "no risk with this gear: no warm colour at a hard pull");
  // The gauge stays whole in the page with the zone's collar and the ghost's notch at its left
  const edge = gaugeGeom({ cx: -500, cy: 600, pageW: 1920, pageH: 1080, topPx: 105, range: [-30, 45], angleDeg: 0, pull: 0.5, pullMin: 0.08, zone });
  assert.ok(edge.meter.x - edge.meter.w / 2 - GAUGE.collarPx - 2 - 1.7 * GAUGE.ghostHalfPx >= GAUGE.edgePx, "the ghost's notch is clear of the left tab");
});

test("the last shot's mark after a launcher buy: at the pull that gives the same speed", () => {
  // A clear with the Heavy Coil (26 m/s) at a pull of 0.8: 20.8 m/s. With the Super Coil (34 m/s): 0.61
  const ghost = { pull: 0.8, speed: 20.8, launcher: "cannon" };
  assert.equal(ghostPull(ghost, 26), 0.8);
  assert.ok(Math.abs(ghostPull(ghost, 34) - 20.8 / 34) < 1e-9);
  assert.equal(ghostPull({ pull: 0.9, speed: 30 }, 26), 1, "a weaker launcher: the mark stays in the meter");
  assert.equal(ghostPull({ pull: 0.7 }, 34), 0.7, "no speed: the pull as it was");
  assert.equal(ghostPull({ pull: 0.7, speed: 12 }, 0), 0.7);
});

// The shop (client/src/range_shop.js): the kit rows as the server sends them (server/range_progress.py payload)
const SHOP_KIT = {
  sling: ["launcher", "Sling", 0, [[18, 0, "Sling"], [22, 60, "Thick Band"], [26, 210, "Giant Band"]]],
  cannon: ["launcher", "Spring Cannon", 1, [[0, null, ""], [18, null, "Spring Cannon"], [26, 115, "Heavy Coil"], [34, 290, "Super Coil"]]],
  helmet: ["gear", "Helmet", 0, [[1, 0, ""], [1.6, 15, "Hard Hat"], [2.4, 150, "Crash Helmet"]]],
  kneepads: ["gear", "Kneepads", 0, [[1, 0, ""], [1.45, 55, "Foam Pads"], [2.1, 145, "Spring Guards"]]],
  chestpad: ["gear", "Chest Pad", 0, [[1, 0, ""], [1.43, 80, "Puffy Vest"], [2.4, 240, "Stunt Armor"]]],
};
function shopWallet(levels = {}, worn = {}, next = []) {
  const kit = Object.entries(SHOP_KIT).map(([key, [kind, name, wearMin, tiers]]) => ({
    key,
    name,
    kind,
    level: levels[key] || 0,
    worn: worn[key] ?? levels[key] ?? 0,
    wear_min: wearMin,
    text: `${name} text`,
    tiers: tiers.map(([value, price, tname], i) => ({ level: i, name: tname, value, price: i === 0 ? null : price, free_at: key === "cannon" && i === 1 ? 2 : null })),
  }));
  return { kit, next, launcher_pick_from: 3 };
}

test("the shop: his machine is the first class, the poses the second, one pose for sale at a time, and a shelf names the stage that its buy opens", async () => {
  const { SHOP, shopModel } = await import("../../client/src/range_shop.js");
  // Your Track (machine-1): the machine is the core of the game, so its class comes first
  assert.deepEqual(SHOP.classes.slice(0, 2).map((c) => c.key), ["machine", "moves"]);
  const mItems = SHOP.classes[0].order;
  assert.equal(mItems[0], "m_track", "more track first");
  assert.ok(mItems.includes("m_deck") && mItems.includes("m_tube"), "the platform and the new pieces are for sale");
  // The pose rows as the server sends them (server/range_progress.py KIT, kind "pose")
  const pose = (key, name, hold, price, level, forSale, after, teach) => ({
    key, name, kind: "pose", level, worn: level, wear_min: 1, text: `Hold ${hold} in flight.`, hold, for_sale: forSale, after, teach,
    tiers: [{ level: 0, name: "", value: 0, price: null }, { level: 1, name, value: 1, price }],
  });
  const wal = (spread, updraftCleared) => {
    const w = shopWallet();
    w.kit.push(pose("pose_spread", "Spread", "Space", 8, spread, true, "", "updraft"));
    w.kit.push(pose("pose_ball", "Ball", "A", 50, 0, updraftCleared, "updraft", "wallkick"));
    w.courses = [{ key: "updraft", name: "Updraft", open: spread > 0, cleared: updraftCleared ? 1 : 0, opens_after: 1, needs: "pose_spread" },
      { key: "wallkick", name: "Wall Kick", open: false, cleared: 0, opens_after: 1, needs: "pose_ball" }];
    return w;
  };
  const moves = (m) => m.classes.find((c) => c.key === "moves").items;
  // A new player: the Spread is for sale, and its shelf names its stage. The Ball comes later
  const fresh = moves(shopModel({ wallet: wal(0, false), moneyCents: 2000 }));
  assert.deepEqual(fresh.map((i) => i.key), ["pose_spread", "pose_ball"]);
  assert.equal(fresh[0].shelf.next.state, "buy");
  assert.equal(fresh[0].text, "Hold Space in flight. The buy opens its stage: Updraft.");
  assert.equal(fresh[0].lock, null);
  assert.equal(fresh[1].lock, "For sale when you clear Updraft.");
  assert.equal(fresh[1].lockBadge, "Later");
  // He owns the Spread and cleared the Updraft: the Ball is for sale
  const later = moves(shopModel({ wallet: wal(1, true), moneyCents: 20000 }));
  assert.equal(later[0].text, "Hold Space in flight.");
  assert.equal(later[1].lock, null);
  assert.equal(later[1].shelf.next.state, "buy");
  // A stage that lends its kit does not lend a pose: the shelf stays a shop
  const lent = moves(shopModel({ wallet: wal(1, true), moneyCents: 20000, freeKit: true }));
  assert.equal(lent[1].shelf.next.state, "buy");
});

test("the shop: a launcher tier that his body cannot use yet names the gear to buy first", async () => {
  const { shopModel } = await import("../../client/src/range_shop.js");
  const by = (m, k) => m.classes.flatMap((c) => c.items).find((i) => i.key === k);
  // The Heavy Coil and the Puffy Vest are his. The Super Coil gives no faster whole launch (wallet.kit[].use)
  const w = shopWallet({ sling: 1, cannon: 2, helmet: 1, chestpad: 1 });
  w.kit.find((r) => r.key === "cannon").use = { safe_now: 24.5, safe_next: 24.3, use: false, held: "chestpad" };
  w.kit.find((r) => r.key === "sling").use = { safe_now: 19.2, safe_next: 19.6, use: true, held: "" };
  const m = shopModel({ wallet: w, levelIdx: 4, launcher: "cannon", moneyCents: 40000 });
  const next = by(m, "cannon").shelf.next;
  assert.equal(next.name, "Super Coil");
  assert.equal(next.held, "chestpad");
  assert.equal(next.line, "34 m/s at a full pull. Buy the Stunt Armor first: his body cannot take a faster launch yet.");
  assert.equal(next.state, "buy", "the tier stays for sale: the shelf only says the truth");
  assert.equal(by(m, "sling").shelf.next.line, "26 m/s at a full pull: 18% faster than the Thick Band.");
  // No gear for sale covers the part: the line names no gear
  w.kit.find((r) => r.key === "cannon").use = { safe_now: 33.8, safe_next: 33.4, use: false, held: "" };
  assert.equal(by(shopModel({ wallet: w, levelIdx: 4, launcher: "cannon", moneyCents: 40000 }), "cannon").shelf.next.line, "34 m/s at a full pull. His body cannot take a faster launch yet.");
  // The tiers that he owns keep their plain lines
  assert.equal(by(m, "cannon").shelf.own.line, "26 m/s at a full pull: 44% faster than the Spring Cannon.");
});

test("the shop: every item by class with its tiers, prices, plain lines, owned and worn, the locked cannon and what opens it", async () => {
  const { SHOP, shopModel } = await import("../../client/src/range_shop.js");
  // Nothing owned, $20 in the wallet, stage 1
  const fresh = shopModel({ wallet: shopWallet({}, {}, [{ key: "helmet", tier: "Hard Hat", price: 15 }]), moneyCents: 2000 });
  assert.deepEqual(fresh.classes.map((c) => c.key), SHOP.classes.map((c) => c.key));
  const cls = (m, k) => m.classes.find((c) => c.key === k);
  assert.deepEqual(fresh.classes.map((c) => c.key), ["machine", "moves", "launchers", "body", "flight", "toys"]);
  assert.deepEqual(cls(fresh, "launchers").items.map((i) => i.key), ["sling", "cannon"]);
  assert.deepEqual(cls(fresh, "body").items.map((i) => i.key), ["helmet", "chestpad", "kneepads"]);
  assert.equal(cls(fresh, "flight").items.length, 0);
  assert.ok(cls(fresh, "flight").empty.length > 0, "flight gear: an empty class says so");
  const by = (m, k) => m.classes.flatMap((c) => c.items).find((i) => i.key === k);
  const sling = by(fresh, "sling");
  assert.deepEqual(sling.tiers.map((t) => t.state), ["on", "short", "later"]);
  assert.equal(sling.inUse, true);
  assert.equal(sling.tiers[0].line, "18 m/s at a full pull.");
  assert.equal(sling.tiers[1].line, "22 m/s at a full pull: 22% faster than the Sling.");
  assert.equal(sling.tiers[1].short, 4000, "$60 with $20: $40 more");
  assert.equal(sling.tiers[2].after, "Thick Band");
  // The cannon: locked, its first tier free with the clear of stage 2, no tier 0 shown
  const cannon = by(fresh, "cannon");
  assert.equal(cannon.locked, true);
  assert.equal(cannon.lock, "Free when you clear stage 2.");
  assert.deepEqual(cannon.tiers.map((t) => [t.level, t.state]), [[1, "free"], [2, "later"], [3, "later"]]);
  assert.equal(cannon.tiers[0].line, "18 m/s at a full pull.");
  // Gear: not locked; no "None" row before a tier is his; the Hard Hat is in reach
  const helmet = by(fresh, "helmet");
  assert.equal(helmet.locked, false);
  assert.deepEqual(helmet.tiers.map((t) => [t.level, t.state]), [[1, "buy"], [2, "later"]]);
  assert.equal(helmet.tiers[0].line, "His head gets 60% tougher.");
  assert.equal(fresh.canBuy, 1);
  assert.deepEqual(fresh.offer, { key: "helmet", label: "Hard Hat", price: 15, ok: true, short: 0 });

  // Stage 3 after two clears: the cannon is his, a Hard Hat bought, the Thick Band bought and the Sling fitted
  const lv = { sling: 1, cannon: 1, helmet: 1 };
  const some = shopModel({ wallet: shopWallet(lv, { sling: 0 }), levelIdx: 2, launcher: "sling", phase: "room", moneyCents: 7000 });
  const s2 = by(some, "sling");
  assert.deepEqual(s2.tiers.map((t) => t.state), ["on", "owned", "short"]);
  const c2 = by(some, "cannon");
  assert.equal(c2.locked, false);
  assert.equal(c2.canUse, true, "stage 3, before a launch: Use");
  assert.deepEqual(c2.tiers.map((t) => t.state), ["on", "short", "later"]);
  const h2 = by(some, "helmet");
  assert.deepEqual(h2.tiers.map((t) => [t.name, t.state]), [["None", "owned"], ["Hard Hat", "on"], ["Crash Helmet", "short"]]);
  assert.equal(h2.tiers[0].line, "Nothing on: no protection.");
  assert.equal(some.offer, null);
  // After a run (the tally): Use waits for the start; on stage 2 it waits for stage 3
  assert.equal(by(shopModel({ wallet: shopWallet(lv), levelIdx: 2, phase: "tally", moneyCents: 0 }), "cannon").canUse, false);
  assert.ok(by(shopModel({ wallet: shopWallet(lv), levelIdx: 2, phase: "tally", moneyCents: 0 }), "cannon").useNote.length > 0);
  assert.equal(by(shopModel({ wallet: shopWallet(lv), levelIdx: 1, phase: "room", moneyCents: 0 }), "cannon").useNote, "You can pick it from stage 3.");
  // The offer when short
  const short = shopModel({ wallet: shopWallet({}, {}, [{ key: "kneepads", tier: "Foam Pads", price: 55 }]), moneyCents: 2050 });
  assert.deepEqual(short.offer, { key: "kneepads", label: "Foam Pads", price: 55, ok: false, short: 3450 });
  // No wallet yet: an empty shop, no throw
  assert.ok(shopModel({ wallet: null }).classes.every((c) => c.items.length === 0));
});

test("the shop's shelves: yours, the next step with its price, and the one after it", async () => {
  const { shopModel } = await import("../../client/src/range_shop.js");
  const by = (m, k) => m.classes.flatMap((c) => c.items).find((i) => i.key === k);
  const lvl = (t) => (t ? t.level : null);
  const places = (it) => [lvl(it.shelf.own), lvl(it.shelf.next), lvl(it.shelf.later)];
  // A new player with $20: the Sling is his, the Thick Band is next, the Giant Band is the outline
  const fresh = shopModel({ wallet: shopWallet(), moneyCents: 2000 });
  assert.deepEqual(places(by(fresh, "sling")), [0, 1, 2]);
  assert.equal(by(fresh, "sling").shelf.next.state, "short");
  // The locked cannon: nothing is his, the free first tier is next, the Heavy Coil is the outline
  assert.deepEqual(places(by(fresh, "cannon")), [null, 1, 2]);
  assert.equal(by(fresh, "cannon").shelf.next.state, "free");
  // Gear with nothing on: the Hard Hat is a buy, the Crash Helmet is the outline
  assert.deepEqual(places(by(fresh, "helmet")), [null, 1, 2]);
  assert.equal(by(fresh, "helmet").shelf.next.state, "buy");
  assert.deepEqual(by(fresh, "helmet").shelf.others, []);
  assert.equal(by(fresh, "helmet").shelf.top, false);
  // Each shelf has one step only: one buy button for each item at most
  for (const it of fresh.classes.flatMap((c) => c.items)) {
    assert.ok(!it.shelf.next || it.shelf.next.level > (it.shelf.own?.level ?? -1), `${it.key}: the next step is above his tier`);
    assert.ok(!it.shelf.later || it.shelf.later.level === it.shelf.next.level + 1, `${it.key}: the outline is the tier after the next`);
  }
  // He owns the Thick Band and wears the Sling: the Sling is on, the Thick Band is a small button
  const some = shopModel({ wallet: shopWallet({ sling: 1, cannon: 1, helmet: 1 }, { sling: 0 }), levelIdx: 2, moneyCents: 7000 });
  assert.deepEqual(places(by(some, "sling")), [0, 2, null]);
  assert.deepEqual(by(some, "sling").shelf.others.map((t) => t.name), ["Thick Band"]);
  // The Hard Hat is on: "None" is the other choice, the Crash Helmet is next, and no tier is after it
  assert.deepEqual(places(by(some, "helmet")), [1, 2, null]);
  assert.deepEqual(by(some, "helmet").shelf.others.map((t) => t.name), ["None"]);
  // The top tier is his: no next step, no outline
  const top = shopModel({ wallet: shopWallet({ sling: 2, cannon: 3, helmet: 2 }), levelIdx: 5, moneyCents: 0 });
  assert.deepEqual(places(by(top, "helmet")), [2, null, null]);
  assert.equal(by(top, "helmet").shelf.top, true);
  assert.deepEqual(places(by(top, "cannon")), [3, null, null]);
  // A dream tier keeps its mark from the server
  const w = shopWallet({ helmet: 1 });
  w.kit.find((r) => r.key === "helmet").tiers[2].dream = true;
  assert.equal(by(shopModel({ wallet: w, moneyCents: 0 }), "helmet").shelf.next.dream, true);
  assert.equal(by(fresh, "helmet").shelf.next.dream, false);
});

test("flight gear is a wallet row that a long course opens, and LookPan handles endless courses", async () => {
  const { SHOP, shopModel } = await import("../../client/src/range_shop.js");
  assert.deepEqual(SHOP.classes.find((c) => c.key === "flight").order, ["glide", "rail"]);
  // The Glide Suit as the server sends it (server/range_progress.py KIT "glide")
  const glideRow = (level) => ({
    key: "glide",
    name: "Glide Suit",
    kind: "flight",
    level,
    worn: level,
    wear_min: 0,
    text: "Wings",
    tiers: [
      { level: 0, name: "Bare", value: 0, price: null, line: "Arms and legs only: a short glide." },
      { level: 1, name: "Paper Wings", value: 1, price: 260, line: "Paper wings: twice the wing." },
      { level: 2, name: "Stunt Glider", value: 2, price: 700, line: "A full wing: three times the wing." },
    ],
  });
  const wal = (level, open, spread = 1) => {
    const w = shopWallet({}, {}, [{ key: "helmet", tier: "Hard Hat", price: 15 }]);
    w.kit.push(glideRow(level));
    // (the wings act in the Spread: the suit is for sale when he owns it)
    w.kit.push({ key: "pose_spread", name: "Spread", kind: "pose", level: spread, worn: spread, wear_min: 0, for_sale: true,
      tiers: [{ level: 0, name: "", value: 0, price: null, line: "" }, { level: 1, name: "Spread", value: 1, price: 8, line: "" }] });
    w.courses = [{ key: "viaduct", open: false, opens_after: 6 }, { key: "field", open, opens_after: 2 }];
    return w;
  };
  const glide = (m) => m.classes.find((c) => c.key === "flight").items.find((i) => i.key === "glide");
  // No Spread: the suit is locked and says to buy the Spread first (the server refuses the buy)
  const noSpread = shopModel({ wallet: wal(0, true, 0), moneyCents: 99900 });
  assert.equal(glide(noSpread).locked, true);
  assert.equal(glide(noSpread).lockBadge, SHOP.words.needsSpread);
  assert.equal(glide(noSpread).lock, SHOP.words.needsSpreadLine);
  // No long course is open: the suit shows, locked, with what opens it. It is no buy.
  const shut = shopModel({ wallet: wal(0, false), moneyCents: 99900 });
  assert.equal(glide(shut).locked, true);
  assert.equal(glide(shut).lockBadge, SHOP.words.longCourses);
  assert.equal(glide(shut).lock, "For Your Track: clear stage 2 to open it.");
  assert.deepEqual(glide(shut).tiers.map((t) => t.state), ["later", "later"]);
  // Its shelf: nothing is his, the Paper Wings wait behind the lock, the Stunt Glider is the outline
  assert.deepEqual([glide(shut).shelf.own, glide(shut).shelf.next.name, glide(shut).shelf.next.state, glide(shut).shelf.later.name], [null, "Paper Wings", "later", "Stunt Glider"]);
  assert.equal(shut.offer?.key, "helmet");
  // The Field is open: the next tier is a buy with the money, short with less
  const open = shopModel({ wallet: wal(0, true), moneyCents: 26000 });
  assert.equal(glide(open).locked, false);
  assert.deepEqual(glide(open).tiers.map((t) => [t.name, t.state, t.price]), [["Paper Wings", "buy", 260], ["Stunt Glider", "later", 700]]);
  assert.equal(glide(open).tiers[0].line, "Paper wings: twice the wing.");
  assert.equal(glide(shopModel({ wallet: wal(0, true), moneyCents: 100 })).tiers[0].state, "short");
  // Owned: worn, and he can take the wings off
  const own = shopModel({ wallet: wal(1, true), moneyCents: 0 });
  assert.deepEqual(glide(own).tiers.map((t) => t.state), ["owned", "on", "short"]);
  // Endless LookPan after a >2000m run: right tab stays on, pans freely past 2500m, and returns home
  const fieldLv = { key: "field", size: [2000, 32], launch: [0, 5], start_target: [39, 46.5, 0, 12], endless: true, pieces: [] };
  const ff = stageFrames(fieldLv, 3.2, 0, VIEW, 16 / 9, 105 / 1080);
  const H = homeFrame(ff, ff.launcher.w);
  const L = new LookPan();
  L.setBase({ cx: 2400, cy: H.cy, w: H.w, h: H.h, topM: H.topM });
  assert.equal(L.edges(ff.box, H.floorCy).right, true);
  assert.equal(L.edges(ff.box, H.floorCy).left, true);
  for (let t = 0; t < 2; t += 1 / 60) {
    L.keys(1, 0, 1 / 60, ff.box, H.floorCy);
    L.step(1 / 60);
  }
  assert.ok(L.ox > 5, `endless LookPan moved right past 2400 m: ox=${L.ox}`);
  L.home();
  for (let t = 0; t < 3; t += 1 / 60) L.step(1 / 60);
  assert.ok(!L.active && L.ox === 0);
});

test("the playtest's flow fixes: one meaning for Space, a player's pay word, a reload opens the newest stage", () => {
  // Under the card, Space is the primary button's key until the player looks away from Boop
  assert.deepEqual(cardKeys("next", false), { again: "R", next: "Space" });
  assert.deepEqual(cardKeys("again", false), { again: "Space", next: "Enter" });
  assert.deepEqual(cardKeys("next", true), { again: "R", next: "Enter" });
  assert.deepEqual(cardKeys("again", true), { again: "R", next: "Enter" });
  // The side log: no "test pay", the force share of the card's "took 64%"
  assert.equal(payWord({ kind: "first" }), "first clear");
  assert.equal(payWord({ kind: "clear" }), "clear");
  assert.equal(payWord({ kind: "test", value: 0.64 }), "64% force");
  assert.equal(payWord({ kind: "test", value: 1.4 }), "100% force");
  // The Open Field pays for what the flight measured
  assert.equal(payWord({ kind: "distance", value: 412.4 }), "412 m");
  assert.equal(payWord({ kind: "air", value: 37.6 }), "38 s in the air");
  assert.equal(payWord({ kind: "test" }), "force");
  assert.equal(payWord(undefined), "force");
  for (const k of ["first", "clear", "test"]) assert.ok(!/test/.test(payWord({ kind: k, value: 0.5 })));
  // A reload: the newest open stage, never a long course, never a move to the same stage
  assert.equal(resumeLevel(6, 0, ""), 5);
  assert.equal(resumeLevel(3, 0, ""), 2);
  assert.equal(resumeLevel(3, 2, ""), -1);
  assert.equal(resumeLevel(1, 0, ""), -1);
  assert.equal(resumeLevel(6, 0, "field"), -1);
  assert.equal(resumeLevel(undefined, 0, ""), -1);
});

test("an empty shelf says what the player lacks: no rail for the Launch Rail, no wings for the Glide Suit", async () => {
  // 2026-12-09 play-through: the Launch Rail's "Yours" said "No wings"
  const { nothingWord } = await import("../../client/src/range_shop.js");
  assert.equal(nothingWord("flight", "rail"), "No rail");
  // join-1 (2026-12-10): the Booster's "Yours" said "No wings" too
  assert.equal(nothingWord("flight", "booster"), "No booster");
  assert.equal(nothingWord("flight", "glide"), "No wings");
  assert.equal(nothingWord("gear", "helmet"), "Nothing on");
  assert.equal(nothingWord("launcher", "cannon"), "Not yours yet");
  assert.equal(nothingWord("toy", "balloons"), "None yet");
});

test("the card's Shop row with no offer says what is true: the lent kit, all the kit only at its top, else no line (ship-3, 2026-12-09)", async () => {
  const { SHOP, offerLine, shopModel } = await import("../../client/src/range_shop.js");
  // A stage that lends its kit, on a new save with $0: no offer, and the kit is not his
  const lent = shopModel({ wallet: { ...shopWallet(), next: [] }, moneyCents: 0, freeKit: true });
  assert.equal(lent.offer, null);
  assert.equal(offerLine(lent), SHOP.words.lentKit);
  assert.notEqual(offerLine(lent), SHOP.words.allBought);
  // No offer on his own kit, with items still to buy: no line
  const open = shopModel({ wallet: { ...shopWallet(), next: [] }, moneyCents: 0 });
  assert.ok(open.classes.flatMap((c) => c.items).some((i) => !i.shelf.top));
  assert.equal(offerLine(open), "");
  // Each item at its top (shelf.top): "All the kit is yours" is true
  const tops = { ...open, classes: open.classes.map((c) => ({ ...c, items: c.items.map((i) => ({ ...i, shelf: { ...i.shelf, top: true } })) })) };
  assert.equal(offerLine(tops), SHOP.words.allBought);
  // An offer: the row shows the offer, not a line
  assert.equal(offerLine(shopModel({ wallet: shopWallet(), moneyCents: 0 })), "");
});

test("the run card does not cover the stage's goal, and never Boop (ship-3, 2026-12-09: the Rampart's card covered the glass)", async () => {
  const { cardSide } = await import("../../client/src/range_logic.js");
  const W = 1920;
  const cw = 400;
  // The Rampart: Boop stopped left of the wall, the glass at the right end
  const boop = [{ x: 610 }, { x: 905 }];
  const glass = [{ x: 1800 }, { x: 1830 }, { x: 1860 }];
  assert.equal(cardSide(W, cw, boop, glass), "left");
  // Boop under the left place: the card goes right, also over a goal (Boop weighs more)
  assert.equal(cardSide(W, cw, [{ x: 200 }], glass), "right");
  // A goal at the left: the card goes right
  assert.equal(cardSide(W, cw, [{ x: 900 }], [{ x: 150 }]), "right");
  // Nothing under either side: the right, as before
  assert.equal(cardSide(W, cw, [{ x: 900 }], []), "right");
});

// The pose stages' geometry as the page gets them (server/range_flight.py LONG_COURSES, 2026-12-09)
const VERT = Math.PI / 2;
const POSE_STAGES = [
  { key: "gong", size: [10.6, 5.0], launch: [0, 0], pieces: [{ pos: [4.3, 3.9], length: 12.6, angle: 0 }, { pos: [10.0, 1.9], length: 2.0, angle: VERT, params: { need_n: 5200 } }, { pos: [10.6, 1.95], length: 3.9, angle: VERT }] },
  { key: "float", size: [19.2, 5.0], launch: [0, 0], pieces: [{ pos: [3.0, 1.3], length: 2.6, angle: VERT }, { pos: [8.6, 3.9], length: 16, angle: 0 }, { pos: [18.6, 1.95], length: 3.9, angle: VERT, params: { need_n: 450 } }, { pos: [19.2, 1.95], length: 3.9, angle: VERT }] },
  { key: "rampart", size: [26.6, 11.0], launch: [0, 0], pieces: [{ pos: [1.5, 2.6], length: 7, angle: 0 }, { pos: [5.0, 6.8], length: 8.4, angle: VERT }, { pos: [15.8, 11.0], length: 16, angle: 0 }, { pos: [17.0, 2.25], length: 4.5, angle: VERT }, { pos: [26.0, 5.5], length: 11, angle: VERT, params: { need_n: 600 } }, { pos: [26.6, 5.5], length: 11, angle: VERT }] },
  { key: "longhall", size: [48.6, 5.0], launch: [0, 0], pieces: [{ pos: [23.3, 3.9], length: 16, angle: 0 }, { pos: [16.0, 0.6], length: 1.2, angle: VERT }, { pos: [32.0, 0.6], length: 1.2, angle: VERT }, { pos: [48.0, 1.95], length: 3.9, angle: VERT, params: { need_n: 500 } }, { pos: [48.6, 1.95], length: 3.9, angle: VERT }] },
];

test("short stages: in the flight the course fills the page, and Boop is as large as the course allows (2026-12-09)", () => {
  for (const [W, H, tf] of [[1920, 1080, 105 / 1080], [1500, 1190, 0.085], [1280, 720, TOP]]) {
    for (const row of [...STAGES, ...POSE_STAGES]) {
      const tag = `${row.key} ${W}x${H}`;
      const raw = stageFrames(row, 3.2, 0, VIEW, W / H, tf);
      const f = shortFrames(stageFrames(row, 3.2, 0, VIEW, W / H, tf));
      assert.equal(f.short, true, tag);
      // Never wider than the stage's start, never closer than the play view
      assert.ok(f.start <= raw.start + 1e-12 && f.start >= 1, `${tag}: ${f.start} (was ${raw.start})`);
      if (!raw.goalHidden) {
        // A start that shows the goal keeps it: the aim shows the goal (2026-12-08)
        assert.equal(f.start, raw.start, tag);
        assert.equal(f.goalHidden, false, tag);
      } else {
        assert.ok(Math.abs(f.start - Math.max(1, Math.min(raw.start, courseZoom(f)))) < 1e-12, `${tag}: ${f.start}`);
        assert.equal(f.goalHidden, true, tag);
      }
      // The flight: the floor LONG.floorFrac of the height over the bottom, the same width (no zoom)
      const home = homeFrame(f, f.start * f.launcher.w);
      const fl = longFlightHome(home, f.box);
      const floorUp = (f.box.y0 - (fl.floorCy - 0.5 * fl.h)) / fl.h;
      assert.ok(Math.abs(floorUp - LONG.floorFrac) < 1e-9 || fl.floorCy === home.floorCy, `${tag}: floor at ${floorUp}`);
      assert.ok(fl.w === home.w && fl.h === home.h, `${tag}: no zoom`);
      // A start made closer: the course's whole height shows in the flight's floor frame, under the band
      if (f.start < raw.start - 1e-12 && f.start > 1 + 1e-9) {
        const top = fl.floorCy + 0.5 * fl.h - fl.topM;
        assert.ok(Math.abs(top - f.box.y1) < 1e-6, `${tag}: the top ${f.box.y1} at the band ${top}`);
      }
    }
  }
  // 1920x1080: the Float and the Long Hall opened at the cap (Boop about 20 px in the flight). Now
  // Boop is at least 1.5 times as large there, and stages 3 and 5 are closer too
  const at = (row) => shortFrames(stageFrames(row, 3.2, 0, VIEW, 16 / 9, 105 / 1080));
  for (const key of ["float", "longhall"]) {
    const f = at(POSE_STAGES.find((r) => r.key === key));
    assert.ok(f.start * 1.5 <= START.capZoom, `${key}: ${f.start}`);
  }
  assert.ok(at(STAGES[2]).start < 1.5 && at(STAGES[4]).start < 1.7, `${at(STAGES[2]).start} ${at(STAGES[4]).start}`);
  // A course taller than the capped view (the Rampart's ceiling at 11 m) keeps the cap
  assert.equal(at(POSE_STAGES[2]).start, START.capZoom);
  // A long course is not a short stage (its own frames: longFrames)
  const via = { key: "viaduct", size: [165, 26], launch: [0, 5], start_target: [58.5, 67.5, 0, 12], course_map: true, pieces: [] };
  const lf = longFrames(stageFrames(via, 3.2, 0, VIEW, 16 / 9, 105 / 1080), stageFrames(STAGES[0], 3.2, 0, VIEW, 16 / 9, 105 / 1080));
  const startLong = lf.start;
  assert.equal(shortFrames(lf).short, undefined);
  assert.equal(lf.start, startLong);
  // The release on the Long Hall: the view goes up to the flight's floor on the follow's spring. It
  // never zooms, never jumps, and Boop stays in the frame
  const f = at(POSE_STAGES[3]);
  const home0 = homeFrame(f, f.start * f.launcher.w);
  const home = longFlightHome(home0, f.box);
  assert.ok(home.floorCy > home0.floorCy + 0.5, "the flight's floor is lower on the page than the aim's");
  const tgt = new ScrollTarget();
  const cam = new ScrollCamera();
  cam.cut(home0);
  let [x, y] = f.anchor;
  tgt.reset([x, y]);
  const a = (16 * Math.PI) / 180;
  let vx = 13 * Math.cos(a);
  let vy = 13 * Math.sin(a);
  const dt = 1 / 60;
  let maxStep = 0;
  let prevV = 0;
  let maxDv = 0;
  let out = 0;
  for (let i = 0; i < 180; i++) {
    vy -= FOLLOW.g * dt;
    x += vx * dt;
    y += vy * dt;
    if (y < f.box.y0 + 0.2) {
      y = f.box.y0 + 0.2;
      vy = 0;
      vx *= 0.98;
    }
    const T = tgt.update([x, y], [vx, vy], dt, home, f.box, [], FOLLOW.g);
    const cy0 = cam.cy;
    cam.step(T, dt, { x, y, vx, vy, ay: y > f.box.y0 + 0.25 ? -FOLLOW.g : 0, floorY: f.box.y0 + 0.08, minCy: home.floorCy });
    assert.equal(cam.w, home0.w, "the flight never zooms");
    maxStep = Math.max(maxStep, Math.abs(cam.cy - cy0));
    maxDv = Math.max(maxDv, Math.abs(cam.vy - prevV));
    prevV = cam.vy;
    if (Math.abs(x - cam.cx) > 0.5 * cam.w || Math.abs(y - cam.cy) > 0.5 * cam.h) out += 1;
  }
  assert.equal(out, 0, "Boop left the frame");
  assert.ok(maxStep < 0.12, `the view moved ${maxStep} m in one frame`);
  assert.ok(maxDv < 0.6, `its speed changed ${maxDv} m/s in one frame`);
  // At the end he rolls on the floor: the floor stands low on the page (about LONG.floorFrac)
  const floorUp = (f.box.y0 - (cam.cy - 0.5 * cam.h)) / cam.h;
  assert.ok(Math.abs(floorUp - LONG.floorFrac) < 0.04, `the floor at ${floorUp.toFixed(3)} of the height`);
});
