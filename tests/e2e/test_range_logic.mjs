// The Range's page logic (client/src/range_logic.js) with no WebGL: frames, camera, aim, card.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

import {
  BEATS,
  CANNON,
  GOAL_SIGN,
  LAYERS,
  REST_DEG,
  SEAT,
  ScrollCamera,
  ScrollTarget,
  applyMatrix,
  bodyMatrix,
  cameraDistance,
  cannonLift,
  cannonLowest,
  farFor,
  goalSign,
  layerHalfWidth,
  layerSlots,
  pullSquash,
  rangeLoopLevels,
  recoilAt,
  restAngleFor,
  seatPose,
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
  AIM,
  AIM_ARROW,
  aimArc,
  aimArrow,
  arrowShape,
  aimFromDrag,
  dragFullM,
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
} from "../../client/src/range_logic.js";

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

const VIEW = [6.8, 3.825];
const TOP = 0.14; // the page's top band: 100 px of 720

test("the launcher view is 6.8 m wide at 16:9 with the launcher at its place and the floor at the bottom", () => {
  const f = stageFrames(S1, 3.2, 0, VIEW, 16 / 9, TOP);
  assert.equal(f.launcher.w, 6.8);
  assert.ok(Math.abs(f.launcher.h - 3.825) < 1e-9);
  // Boop (0.39 m) stands about 74 px tall at 720p
  const px = (0.39 / f.launcher.h) * 720;
  assert.ok(px > 70 && px < 85, px);
  const left = f.launcher.cx - f.launcher.w / 2;
  const back = 3.2 - left;
  assert.ok(back >= LAUNCHER_FRAC * f.launcher.w - 1e-9 && back >= LAUNCHER_BACK_M - 1e-9);
  assert.ok(Math.abs(back - Math.max(LAUNCHER_FRAC * f.launcher.w, LAUNCHER_BACK_M)) < 1e-9);
  assert.ok(Math.abs(f.launcher.cy - f.launcher.h / 2 - -FOLLOW.floorMarginM) < 1e-9);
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
    cam.step(T, dt, { x, y, vx: raw[0], vy: raw[1], ay: y > 0.25 ? -9.81 : 0, floorY: 0.15, minCy: f.box.y0 - FOLLOW.floorMarginM + 0.5 * f.launcher.h });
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
          assert.ok(r.cy >= f.box.y0 - FOLLOW.floorMarginM + 0.5 * r.h - 0.2, `${tag}: a dip under the floor frame`);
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
      const dt = 1 / 60;
      const velS = [0, 0];
      let pv = null;
      const rows = [];
      for (const [x, y] of fl.com) {
        const raw = pv ? [(x - pv[0]) / dt, (y - pv[1]) / dt] : [0, 0];
        if (pv) {
          const ka = 1 - Math.exp(-dt / 0.06);
          velS[0] += (raw[0] - velS[0]) * ka;
          velS[1] += (raw[1] - velS[1]) * ka;
        } else tgt.reset([x, y]);
        pv = [x, y];
        const T = tgt.update([x, y], velS, dt, f.launcher, f.box, walls);
        cam.step(T, dt, { x, y, vx: raw[0], vy: raw[1], ay: y > f.box.y0 + 0.32 ? -FOLLOW.g : 0, floorY: f.box.y0 + 0.08, minCy: f.box.y0 - FOLLOW.floorMarginM + 0.5 * f.launcher.h });
        assert.ok(Math.abs(x - cam.cx) <= 0.5 * cam.w - 0.15, `${tag}: x at the edge`);
        assert.ok(y - cam.cy <= 0.5 * cam.h - cam.topM - 0.3, `${tag}: under the top band`);
        assert.ok(y - cam.cy >= -0.5 * cam.h + 0.25, `${tag}: over the bottom`);
        assert.ok(Math.hypot(cam.ax, cam.ay) <= FOLLOW.accelMax + 1e-6, tag);
        assert.ok(cam.cy >= f.box.y0 - FOLLOW.floorMarginM + 0.5 * cam.h - 0.2, `${tag}: a dip under the floor frame`);
        assert.equal(cam.w, f.launcher.w);
        rows.push({ vx: cam.vx, vy: cam.vy, cx: cam.cx, cy: cam.cy });
      }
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
  // 12 m/s at 20 deg: a low hop; the view stays at its floor frame
  const low = fly(f, 12, 20, { frames: 240 });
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

test("the drag of a full pull: a share of the page's width, the same at any zoom, never under the stroke", () => {
  // The owner's stage 1 fault (docs/worklog/opus-range.md 20): 1 to 1 made a full pull a drag of the
  // sling's stroke on the screen, 130 px at 1920 wide; Jelly cleared stage 1 at 0 deg only from
  // about 84 to 98 px
  const view = 6.8; // m, the launcher view's width
  for (const [stroke, w] of [[0.45, 1920], [0.6, 1500], [0.3, 1280]]) {
    const px = (dragFullM(stroke, view) / view) * w;
    assert.ok(Math.abs(px - AIM.fullDragFrac * w) < 1e-6, `${stroke} m at ${w} px: ${px}`);
    assert.ok(px >= 200, `a full pull is a long drag: ${px} px at ${w} wide`);
  }
  // The same share of the page when the view zooms out
  assert.ok(Math.abs(dragFullM(0.45, 10) / 10 - AIM.fullDragFrac) < 1e-12);
  // Never shorter than the launcher's stroke (a very narrow view)
  assert.equal(dragFullM(0.45, 1), 0.45);
  // At 1920 wide a full pull is about 2.4 times the stroke on the screen
  assert.ok(Math.abs((AIM.fullDragFrac * 6.8) / 0.45 - 2.42) < 0.01);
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

test("the card's one line names the cause in plain words", () => {
  assert.match(causeLine({ result: "clear" }), /Cleared/);
  assert.equal(causeLine({ result: "ko", part: "pelvis", why: "crush_launch" }), "Too hard: his hips took the launcher's push and knocked him out. Pull less, or wear a chest pad.");
  assert.equal(causeLine({ result: "ko", part: "head", why: "crush" }), "Too hard: his head took the hit and knocked him out. Pull less, or wear a helmet.");
  assert.equal(causeLine({ result: "pop", part: "leg_l", why: "tear" }), "Too hard: his left leg stretched too far and popped off. Pull less, or wear kneepads.");
  assert.equal(causeLine({ result: "pop", part: "arm_r", why: "tear" }), "Too hard: his right arm stretched too far and popped off. Pull less.");
  // The advice follows the gear that the player owns: a better tier, or only "Pull less." at the top
  const hips = { result: "ko", part: "pelvis", why: "crush_launch" };
  const pad = (level) => [{ key: "chestpad", level, top: 2 }, { key: "helmet", level: 0, top: 2 }];
  assert.equal(causeLine(hips, pad(0)), "Too hard: his hips took the launcher's push and knocked him out. Pull less, or wear a chest pad.");
  assert.equal(causeLine(hips, pad(1)), "Too hard: his hips took the launcher's push and knocked him out. Pull less, or wear a better chest pad.");
  assert.equal(causeLine(hips, pad(2)), "Too hard: his hips took the launcher's push and knocked him out. Pull less.");
  // The sling's pouch holds his chest: its over-pull snaps the chest
  const chest = { result: "ko", part: "torso", why: "crush_launch", launcher: "sling" };
  assert.equal(causeLine(chest, pad(0)), "Too hard: the sling snapped his chest and knocked him out. Pull less, or wear a chest pad.");
  assert.equal(causeLine({ ...chest, launcher: "cannon" }, pad(0)), "Too hard: his chest took the launcher's push and knocked him out. Pull less, or wear a chest pad.");
  const soft = causeLine({ result: "weak", why: "soft", piece: "door", goals: [{ key: "door", force_n: 600, need_n: 1200, hits: 1, met: false }] });
  assert.equal(soft, "Too soft: the door took 50% of what it needs.");
  assert.match(causeLine({ result: "weak", why: "short", piece: "bell", goals: [{ key: "bell", hits: 0 }] }), /did not reach the bell/);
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
  // A tear: no kit answers it, the material does (once the swatches show)
  const tear = { result: "pop", part: "arm_l", why: "tear" };
  assert.ok(cardModel({ run: tear, eco, last: {}, moneyCents: 0, levelIdx: 5, levelsOpen: 6, levelCount: 6, materialsOpen: true }).line.endsWith("A firmer material holds together."));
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

test("real flights at a page's low, uneven frame rate: no shake", () => {
  // The page steps the camera once a frame, with its own speed of Boop from frame to frame
  // (range_mode trackCom): at 12 and 25 frames a second (a CPU renderer, a slow machine), each frame
  // 0.8 to 1.2 of the mean, the turns of the view are counted on its place frame to frame, as proof 2.
  // (A server behind real time makes his drawn place stall and jump: the view then follows a jerky
  // Boop. Not covered here: docs/worklog/opus-range.md section 17.7.)
  const data = JSON.parse(fs.readFileSync(new URL("./fixtures/range_flights.json", import.meta.url), "utf8"));
  let seed = 7;
  const rand = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
  for (const fl of data.flights) {
    for (const fps of [12, 25]) {
      const tag = `${fl.level.key} ${fl.launcher} ${fl.pull} ${fl.angle_deg} at ${fps} fps`;
      const f = stageFrames(fl.level, fl.rig[0], fl.rig[1], [6.8, 3.825], 16 / 9, 0.14);
      const walls = wallBoxes(fl.level, fl.rig[0], fl.rig[1], []);
      const P = fl.com;
      const T = (P.length - 1) / 60;
      const at = (t) => {
        const k = Math.min(P.length - 1.000001, t * 60);
        const i = Math.floor(k);
        const u = k - i;
        return [P[i][0] + (P[i + 1][0] - P[i][0]) * u, P[i][1] + (P[i + 1][1] - P[i][1]) * u];
      };
      const cam = new ScrollCamera();
      cam.cut(f.launcher);
      const tgt = new ScrollTarget();
      let t = 0;
      let com = at(0);
      let vel = [0, 0];
      tgt.reset(com);
      const minCy = f.box.y0 - FOLLOW.floorMarginM + 0.5 * f.launcher.h;
      const rows = [];
      let prev = null;
      while (t < T) {
        const dt = (1 / fps) * (0.8 + 0.4 * rand());
        t += dt;
        const c = at(Math.min(t, T));
        const raw = [(c[0] - com[0]) / dt, (c[1] - com[1]) / dt];
        const a = 1 - Math.exp(-dt / 0.06);
        vel = [vel[0] + (raw[0] - vel[0]) * a, vel[1] + (raw[1] - vel[1]) * a];
        com = c;
        const T2 = tgt.update(c, vel, dt, f.launcher, f.box, walls);
        cam.step(T2, dt, { x: c[0], y: c[1], vx: raw[0], vy: raw[1], ay: c[1] > f.box.y0 + FOLLOW.airM ? -FOLLOW.g : 0, floorY: f.box.y0 + 0.08, minCy });
        if (prev) rows.push({ vx: (cam.cx - prev[0]) / dt, vy: (cam.cy - prev[1]) / dt, cx: cam.cx, cy: cam.cy, t });
        prev = [cam.cx, cam.cy];
        assert.ok(Math.hypot(cam.ax, cam.ay) <= FOLLOW.accelMax + 1e-6, `${tag}: the acceleration`);
      }
      // The turns by the page's clock (rows carry their own time)
      for (const key of ["vx", "vy"]) {
        const pk = key === "vx" ? "cx" : "cy";
        let sign = 0;
        let last = null;
        let n = 0;
        for (let i = 1; i < rows.length; i++) {
          const r = rows[i];
          if (Math.abs(r[key]) < 0.05) continue;
          const sg = Math.sign(r[key]);
          if (sign && sg !== sign) {
            const turnAt = rows[i - 1][pk]; // the turning point: the start of the step that turned
            if (last && r.t - last.t < 0.4 && Math.abs(turnAt - last.p) >= 0.02) n++;
            last = { t: r.t, p: turnAt };
          }
          sign = sg;
        }
        assert.equal(n, 0, `${tag}: a shake in ${key === "vx" ? "x" : "y"}`);
      }
    }
  }
});
