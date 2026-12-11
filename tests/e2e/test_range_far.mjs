// The Far Field's page logic (client/src/range_far.js) and its snapshot extension
// (client/src/protocol.js decodeRangeFarExt). Run: node --test tests/e2e/test_range_far.mjs
import test from "node:test";
import assert from "node:assert/strict";

import { FAR_CAM, FarCam, HERO, PUFF, PuffSpring, STRETCH, StretchSpring, fmtDistance, heroLift, heroSize, landmarkNear, makeFarLayout, smoothMax, stretchMatrix } from "../../client/src/range_far.js";
import { FAR_FLAG, decodeRangeFarExt } from "../../client/src/protocol.js";
import { bodyMatrix, matrixSize } from "../../client/src/range_logic.js";

// HELLO.range.far as the server sends it (server/range_far.py hello_json, 2026-12-09)
const HELLO_FAR = {
  from_m: 120.0,
  lap0_m: 400.0,
  lap_grow: 2.0,
  bands: [["pond", 0.0, 0.16], ["meadow", 0.16, 0.3], ["turf", 0.3, 0.34], ["ice", 0.34, 0.62], ["hills", 0.62, 0.74], ["meadow", 0.74, 0.84], ["turf", 0.84, 1.0]],
  chimney: { share: 0.19, width_m: 52.0, w0: 55.0, top_m: 220.0 },
  catchers: [[0.36, 1.0], [0.5, 2.2], [0.8, 5.0]],
  catch: { h0: 6.0, h_grow: 1.9, r_share: 0.62, laps: 5, crew_at_km: [40, 120, 250], crew_dv_gain: 0.1, crew_wind_s: 3.0, crew_gain_from_lap: 3, dv0: 26.0, dv_grow: 1.7, angle_deg: 27.0, pull_s: 0.42 },
  hill: { height: 7.0, wave: 26.0 },
  pond: { sink: 0.22, skip_mps: 8.0 },
  air: { thick_m: 400.0, scale_m: 600.0 },
  gale: { floor_m: 60.0, per_m: 0.55, knee_m: 100.0, low_per_m: 1.5, ramp_m: 60.0, sink: 0.07, down: 2.5, down_full: 8.0 },
  cloud_decks: [150.0, 500.0, 1500.0, 4000.0, 9000.0],
  rail: { gain: [1.0, 1.45, 1.9, 2.6], len_m: [0.0, 120.0, 240.0, 420.0], names: ["", "Hop Rail", "Zip Rail", "Sky Rail"], acc: 260.0 },
  landmarks: [[100.0, "cone"], [250.0, "spring"], [500.0, "donut"], [1000.0, "duck"], [2500.0, "pancakes"], [5000.0, "lamp"], [10000.0, "moon"], [25000.0, "cheese"], [50000.0, "ringworld"], [100000.0, "goldboop"]],
};

const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} is not ${b}`);

test("no data gives no layout", () => {
  assert.equal(makeFarLayout(null), null);
  assert.equal(makeFarLayout({}), null);
});

test("the laps double, and each thing stands where the server puts it", () => {
  const L = makeFarLayout(HELLO_FAR);
  assert.deepEqual(L.lapSpan(0), [120, 400]);
  assert.deepEqual(L.lapSpan(1), [520, 800]);
  assert.deepEqual(L.lapSpan(2), [1320, 1600]);
  assert.equal(L.lapOf(50), -1);
  assert.equal(L.lapOf(120), 0);
  assert.equal(L.lapOf(519.9), 0);
  assert.equal(L.lapOf(520), 1);
  assert.equal(L.bandAt(50), "yard");
  assert.equal(L.bandAt(130), "pond");
  assert.equal(L.bandAt(200), "meadow");
  assert.equal(L.bandAt(300), "ice");
  assert.equal(L.bandAt(380), "hills");
  assert.equal(L.bandAt(600), "pond"); // lap 1 starts with its pond
  // One chimney for each lap (server lap_chimney: 196 to 248 m, 672 to 724 m)
  const ch = L.chimneysBetween(0, 1000);
  assert.equal(ch.length, 2);
  near(ch[0].x0, 196);
  near(ch[0].x1, 248);
  near(ch[1].x0, 672);
  assert.equal(ch[0].top, 220);
  // The catchers grow with the lap
  const c0 = L.catcher(0, 0);
  near(c0.x, 264);
  near(c0.y, 6);
  near(c0.r, 6 * 0.62);
  const c1 = L.catcher(1, 1);
  near(c1.x, 920);
  near(c1.y, 6 * 1.9 * 2.2);
  near(c1.r, 6 * 1.9 * 2.2 * 0.62);
  assert.equal(L.catcher(0, 9), null);
  // Only the first laps have catchers
  assert.ok(L.catcher(4, 2));
  assert.equal(L.catcher(5, 0), null);
  assert.deepEqual(L.catchersBetween(13000, 40000), []);
  // The Band Crew strings one more lap for each level, and the far bands fling harder (from lap
  // crew_gain_from_lap on: a band of the first laps is the same at each level)
  near(L.catcher(4, 2).dv, 26 * 1.7 ** 4);
  L.setCrew(2);
  assert.ok(L.catcher(5, 0) && L.catcher(6, 2));
  assert.equal(L.catcher(7, 0), null);
  near(L.catcher(4, 2).dv, 26 * 1.7 ** 4 * 1.2);
  assert.equal(L.catcher(4, 2).crew, 2);
  assert.equal(L.catcher(4, 2).hard, 2);
  near(L.catcher(3, 0).dv, 26 * 1.7 ** 3 * 1.2);
  near(L.catcher(2, 1).dv, 26 * 1.7 ** 2);
  assert.deepEqual([L.catcher(2, 1).crew, L.catcher(2, 1).hard], [2, 0]);
  near(L.catcher(0, 0).dv, 26);
  assert.ok(L.catchersBetween(13000, 40000).length >= 3);
  L.setCrew(99);
  assert.ok(L.catcher(7, 0)); // the top level
  assert.equal(L.catcher(8, 0), null);
  L.setCrew(0);
  assert.equal(L.catcher(5, 0), null);
  assert.deepEqual(L.catchersBetween(250, 330).map((c) => [c.lap, c.idx]), [[0, 0], [0, 1]]);
  assert.equal(L.railLen[3], 420);
  assert.equal(L.railGain[2], 1.9);
});

test("the bands in a view are cut from the laps that it meets", () => {
  const L = makeFarLayout(HELLO_FAR);
  assert.deepEqual(L.bandsBetween(0, 100), []);
  const b = L.bandsBetween(100, 200);
  assert.deepEqual(b.map((x) => x.kind), ["pond", "meadow"]);
  near(b[0].x0, 120);
  near(b[0].x1, 184);
  // Across the end of lap 0 into lap 1
  const kinds = L.bandsBetween(500, 560).map((x) => `${x.lap}:${x.kind}`);
  assert.deepEqual(kinds, ["0:turf", "1:pond"]);
  // Far out the laps are long: a view of 300 m at 50 km meets few bands
  assert.ok(L.bandsBetween(50000, 50300).length <= 2);
});

test("the jelly hills, the wind over the field and the landmarks", () => {
  const L = makeFarLayout(HELLO_FAR);
  assert.equal(L.hillHeight(367, 368, 416), 0);
  assert.ok(L.hillHeight(392, 368, 416) > 3 && L.hillHeight(392, 368, 416) <= 7);
  assert.ok(L.hillHeight(369, 368, 416) < 1.2); // a ramp at each end
  assert.equal(L.galeAt(40), 0);
  // Two slopes: 1.5 m/s for each metre from 60 m to 100 m, then 0.55
  near(L.galeAt(100), 60);
  near(L.galeAt(160), 93);
  assert.equal(L.galeAt(160, 100), 0); // no wind over the launch yard
  near(L.galeAt(160, 150), 46.5);
  // Data with one slope (no knee): the wind of the first Far Field
  const one = makeFarLayout({ ...HELLO_FAR, gale: { floor_m: 60.0, per_m: 0.7, ramp_m: 60.0 } });
  near(one.galeAt(160), 70);
  assert.deepEqual(L.landmarksBetween(900, 6000).map((m) => m.kind), ["duck", "pancakes", "lamp"]);
  const n = landmarkNear(L, 1200);
  assert.equal(n.last.kind, "duck");
  assert.equal(n.next.kind, "pancakes");
  assert.equal(landmarkNear(L, 2e5).next, null);
});

test("the read-out: metres, then kilometres with three figures", () => {
  assert.equal(fmtDistance(0), "0 m");
  assert.equal(fmtDistance(-4), "0 m");
  assert.equal(fmtDistance(87.4), "87 m");
  assert.equal(fmtDistance(999.4), "999 m");
  assert.equal(fmtDistance(999.6), "1.00 km");
  assert.equal(fmtDistance(1240), "1.24 km");
  assert.equal(fmtDistance(9994), "9.99 km");
  assert.equal(fmtDistance(12440), "12.4 km");
  assert.equal(fmtDistance(124400), "124 km");
  assert.equal(fmtDistance(9995), "10.0 km");
  assert.equal(fmtDistance(99949), "99.9 km");
  assert.equal(fmtDistance(99950), "100 km");
  // One distance, one text: the read-out has the fraction, the run's card has whole metres. The
  // two were "6.89 km" and "6.88 km" for a run of 6885.174 m
  assert.equal(fmtDistance(6885.174), "6.89 km");
  assert.equal(fmtDistance(6885), "6.89 km");
  for (let i = 0; i < 4000; i++) {
    const d = 900 + i * 27.137 + (i % 7) * 0.4999;
    assert.equal(fmtDistance(d), fmtDistance(Math.round(d)), String(d));
  }
  assert.equal(fmtDistance(1234567), "1,235 km");
});

test("the camera starts with no cut, grows with speed and height, and never shakes", () => {
  const cam = new FarCam();
  const home = { w: 12, h: 6.75, topM: 0.4 };
  const floorY = 0;
  const start = { cx: 4, cy: 2.2, w: 12, h: 6.75, topM: 0.4 };
  cam.start(start, home, 2, 1);
  // A launch: 0 to 150 m/s along the field and up
  let x = 2;
  let y = 1;
  let prev = null;
  let kMax = 1;
  let maxStep = 0;
  for (let i = 0; i < 60 * 12; i++) {
    const t = i / 60;
    const vx = Math.min(150, 150 * t);
    const vy = t < 3 ? 40 : -5;
    x += vx / 60;
    y = Math.max(0.3, y + vy / 60);
    const f = cam.step(1 / 60, home, floorY, { x, y, vx, vy });
    if (i === 0) {
      // No cut: the first frame is the frame of before, within a frame's move
      assert.ok(Math.abs(f.cx - start.cx) < 0.2 && Math.abs(f.w - start.w) < 0.2, JSON.stringify(f));
    }
    assert.ok(f.k >= 1 && f.k <= FAR_CAM.kMax * 1.02 + 1e-9);
    assert.ok(Math.abs(f.w / f.h - home.w / home.h) < 1e-9); // the shape of the page stays
    // He stays in the picture
    assert.ok(Math.abs(x - f.cx) < 0.5 * f.w && Math.abs(y - f.cy) < 0.5 * f.h, `off the page at ${t}`);
    // The floor never comes over the middle of the page
    assert.ok(f.cy - 0.5 * f.h <= floorY + 1e-6 || y > f.cy - 0.5 * f.h);
    if (prev) {
      // The view's own move (its place against Boop, and its size) is small in each frame
      const own = Math.abs(f.cx - x - (prev.cx - prev.x));
      maxStep = Math.max(maxStep, own / f.w, Math.abs(f.w - prev.w) / prev.w);
    }
    prev = { ...f, x };
    kMax = Math.max(kMax, f.k);
  }
  assert.ok(kMax > 3.5, `the view grew to ${kMax}`);
  assert.ok(maxStep < 0.02, `the largest own move of the view in a frame: ${maxStep}`);
  // At rest the view eases in to the rest frame (FAR_CAM.restK of the play view) with no overshoot under it
  let kMin = Infinity;
  let last = null;
  for (let i = 0; i < 60 * 8; i++) {
    last = cam.step(1 / 60, home, floorY, { x, y: 0.3, vx: 0, vy: 0 }, true);
    kMin = Math.min(kMin, last.k);
  }
  assert.ok(kMin >= FAR_CAM.restK - 1e-9 && last.k < FAR_CAM.restK + 0.01);
  near(last.w, home.w * FAR_CAM.restK, 0.15);
  // A break near him at rest: the frame holds him and it
  for (let i = 0; i < 60 * 8; i++) last = cam.step(1 / 60, home, floorY, { x, y: 0.3, vx: 0, vy: 0 }, true, x + 8);
  assert.ok(last.cx - 0.5 * last.w < x && last.cx + 0.5 * last.w > x + 8, "him and the break in the frame");
});

test("the camera gives the same path at 60 and at 20 frames a second", () => {
  const run = (hz) => {
    const cam = new FarCam();
    const home = { w: 12, h: 6.75, topM: 0.4 };
    cam.start({ cx: 2, cy: 2, w: 12, h: 6.75 }, home, 2, 1);
    let f = null;
    for (let i = 0; i < 4 * hz; i++) f = cam.step(1 / hz, home, 0, { x: 2 + (90 * (i + 1)) / hz, y: 30, vx: 90, vy: 0 });
    return f;
  };
  const a = run(60);
  const b = run(20);
  near(a.k, b.k, 0.02);
  near(a.cx, b.cx, 0.3);
});

test("smoothMax is a maximum with a soft corner", () => {
  assert.equal(smoothMax(3, 1, 0), 3);
  near(smoothMax(100, 0, 1), 100);
  near(smoothMax(0, 100, 1), 100);
  assert.ok(smoothMax(1, 1, 1) > 1 && smoothMax(1, 1, 1) < 2);
});

test("the stretch follows its target, rings after a touchdown and keeps its limits", () => {
  const sp = new StretchSpring();
  let s = 1;
  for (let i = 0; i < 240; i++) s = sp.step(1.6, 1 / 60);
  near(s, 1.6, 0.02);
  // A touchdown: a squash under the target, then a swing over it (the wobble)
  sp.land(20);
  let lo = Infinity;
  let hi = -Infinity;
  for (let i = 0; i < 120; i++) {
    s = sp.step(1.0, 1 / 60);
    lo = Math.min(lo, s);
    hi = Math.max(hi, s);
    assert.ok(s >= STRETCH.min && s <= STRETCH.max);
  }
  assert.ok(lo < 0.95, `the squash went to ${lo}`);
  for (let i = 0; i < 300; i++) s = sp.step(1.0, 1 / 60);
  near(s, 1, 0.01);
  // A slow page: the same end
  const slow = new StretchSpring();
  for (let i = 0; i < 40; i++) s = slow.step(2.2, 0.1);
  near(s, 2.2, 0.02);
  // An absurd fall does not break the limits
  slow.land(1e6);
  for (let i = 0; i < 60; i++) assert.ok(slow.step(1, 1 / 60) >= STRETCH.min);
  sp.reset();
  assert.equal(sp.step(1, 0), 1);
});

test("the body's matrix: his centre goes to his true place, and his volume stays", () => {
  const apply = (m, p) => [m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13], m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14]];
  const c = [3, 2, 0.1];
  // No stretch: the origin's move alone
  const t = stretchMatrix(1024, 256, c, 1, 0, 1);
  assert.deepEqual(apply(t, [5, 6, 7]), [1029, 262, 7]);
  // A stretch of 2 along (3, 4) / 5
  const m = stretchMatrix(1024, 256, c, 3, 4, 2);
  const cc = apply(m, c);
  near(cc[0], 1027);
  near(cc[1], 258);
  near(cc[2], 0.1);
  const along = apply(m, [c[0] + 0.6, c[1] + 0.8, c[2]]);
  near(Math.hypot(along[0] - cc[0], along[1] - cc[1]), 2); // twice as long along his path
  const across = apply(m, [c[0] - 0.8, c[1] + 0.6, c[2]]);
  near(Math.hypot(across[0] - cc[0], across[1] - cc[1]), 1 / Math.sqrt(2)); // thinner across it
  const det = m[0] * (m[5] * m[10] - m[6] * m[9]) - m[4] * (m[1] * m[10] - m[2] * m[9]) + m[8] * (m[1] * m[6] - m[2] * m[5]);
  near(det, 1, 1e-9);
  // At 100 km the place is still exact to the millimetre (JS numbers, not float32)
  const far = stretchMatrix(100000 + 512, 0, [0.25, 1, 0], 1, 0, 1);
  near(apply(far, [0.251, 1, 0])[0], 100512.251, 1e-9);
});

test("his picture keeps its size on the page in flight, and a grown Boop stands on the ground", () => {
  const apply = (m, p) => [m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13], m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14]];
  // His length on a page of 1920 px, for a frame k times a play view that is homeW m wide
  const px = (k, homeW = 10) => (heroSize(k, homeW) * HERO.bodyM * 1920) / (homeW * k);
  // True size in the play view (10 m wide: about 77 px)
  assert.equal(heroSize(1), 1);
  near(px(1), 76.8);
  // In flight: 170 px near the ground (a skim, a bounce), and 125 px or more in the widest frame
  for (const k of [HERO.fromK, 2, 3, HERO.nearK]) near(px(k), 170, 1e-6);
  near(px(FAR_CAM.kMax), 125, 1e-6);
  for (let k = HERO.nearK; k <= FAR_CAM.kMax; k += 0.1) assert.ok(px(k) >= 125 - 1e-6 && px(k) <= 170 + 1e-6);
  // The size grows with the frame, with no step
  let last = 1;
  for (let k = 1; k <= FAR_CAM.kMax * 1.02; k += 0.01) {
    const g = heroSize(k);
    assert.ok(g >= last - 1e-9 && g - last < 0.2, `at ${k}`);
    last = g;
  }
  // A wider play view (the player's zoom): the same size on the page in flight
  near(px(3, 16), 170, 1e-6);
  assert.equal(heroSize(NaN), 1);
  // The point of the growth: the ground near it, his centre high up. His drawn height grows with
  // his true height for each size
  assert.equal(heroLift(0), 0);
  near(heroLift(0.3), 0.3);
  near(heroLift(1.5), HERO.pivotM);
  assert.equal(heroLift(HERO.liftTopM), 0);
  assert.equal(heroLift(300), 0);
  for (const g of [1, 3, 8, 14]) {
    let lastH = -1;
    for (let h = 0; h <= 30; h += 0.01) {
      const drawn = h + (g - 1) * heroLift(h);
      assert.ok(drawn >= lastH, `size ${g} at ${h}`);
      lastH = drawn;
    }
  }
  // On the ground (his centre 0.45 m over it): the point on the ground stays, his head goes up
  const c = [3, 0.45, 0];
  const m = stretchMatrix(512, 0, c, 1, 0, 1, 2, 0.45);
  const foot = apply(m, [3, 0, 0]);
  near(foot[0], 515);
  near(foot[1], 0);
  near(apply(m, [3, 0.9, 0])[1], 1.8);
  near(apply(m, [3.2, 0.45, 0])[0], 515.4);
  // Near the ground the point is HERO.pivotM under him: his centre moves by a fixed step
  const up = stretchMatrix(0, 0, [0, 1.5, 0], 1, 0, 1, 2, heroLift(1.5));
  near(apply(up, [0, 1.5, 0])[1], 1.5 + HERO.pivotM);
  // High up the point is his centre: his picture is at his true place
  const high = stretchMatrix(0, 0, [0, 50, 0], 1, 0, 1, 9, heroLift(50));
  near(apply(high, [0, 50, 0])[1], 50);
  // With a stretch: the drawn size times the stretch along his path
  const st = stretchMatrix(0, 0, [0, 50, 0], 1, 0, 1.5, 2, 0);
  near(apply(st, [1, 50, 0])[0], 3);
});

test("the things on his body take his drawn size: the size of the body's matrix", () => {
  // No matrix, and a turn of the seat: his true size
  assert.equal(matrixSize(null), 1);
  const c = [2.4, 0.2, 0.01];
  near(matrixSize(bodyMatrix(c, [3, 0.6, 0.01], -Math.PI / 2, [1, 0], 1, 1, [0, 0])), 1);
  // The Far Field: the drawn size G, with or without a stretch along his path (the stretch keeps
  // his volume), at any place of the origin
  for (const g of [1, 2, 9, 40]) {
    near(matrixSize(stretchMatrix(0, 0, [0, 50, 0], 1, 0, 1, g, 0)), g);
    near(matrixSize(stretchMatrix(100512, 256, [3, 0.45, 0], 3, 4, 1.8, g, 0.45)), g);
  }
});

test("TENSE puffs him up with one swing, and the release lets it go", () => {
  const p = new PuffSpring();
  assert.equal(p.step(0, 1 / 60), 1);
  let top = 1;
  let g = 1;
  for (let i = 0; i < 90; i++) {
    g = p.step(1, 1 / 60);
    top = Math.max(top, g);
  }
  near(g, 1 + PUFF.gain, 0.004); // it comes to rest at the puffed size
  assert.ok(top > 1 + PUFF.gain * 1.1 && top < 1 + PUFF.gain * 1.4, String(top)); // one swing over it
  for (let i = 0; i < 90; i++) g = p.step(0, 1 / 60);
  near(g, 1, 0.004);
  // The same result with another frame rate
  const a = new PuffSpring();
  const b = new PuffSpring();
  for (let i = 0; i < 30; i++) a.step(1, 1 / 60);
  for (let i = 0; i < 120; i++) b.step(1, 1 / 240);
  near(a.x, b.x, 1e-6);
});

test("the ground under him: the top of a hill, the floor elsewhere", () => {
  const L = makeFarLayout(HELLO_FAR);
  const hills = L.bandsBetween(L.fromM, L.fromM + 4000).filter((b) => b.kind === "hills");
  assert.ok(hills.length > 0);
  const h = hills[0];
  const mid = (h.x0 + h.x1) / 2;
  near(L.groundUp(mid), L.hillHeight(mid, h.x0, h.x1));
  assert.ok(L.groundUp(mid) > 1);
  assert.equal(L.groundUp(10), 0); // the yard
  const pond = L.bandsBetween(L.fromM, L.fromM + 4000).find((b) => b.kind === "pond");
  assert.equal(L.groundUp((pond.x0 + pond.x1) / 2), 0);
});

test("the snapshot extension decodes to the server's fields", () => {
  const buf = new ArrayBuffer(52);
  const v = new DataView(buf);
  v.setFloat64(0, 102400.0, true);
  v.setFloat64(8, 1280.0, true);
  v.setFloat32(16, 0.75, true); // tense
  v.setFloat32(20, 1.5, true); // stretch
  v.setFloat32(24, -1, true); // no catch
  v.setFloat32(28, 0.25, true); // air density share
  v.setFloat32(32, 222.5, true); // speed
  v.setFloat32(36, 0.5, true); // half the rail is behind him
  v.setUint8(40, 4); // ice
  v.setUint8(41, FAR_FLAG.TOUCH | FAR_FLAG.SKID);
  v.setUint8(42, 3);
  v.setUint8(43, 2);
  v.setFloat32(44, 0.5, true);
  v.setInt8(48, -1);
  v.setUint8(49, 51); // the gust at a fifth of its strength
  v.setUint8(50, 3); // the Band Crew's level
  const d = decodeRangeFarExt(new Uint8Array(buf));
  assert.deepEqual(d, { x0: 102400, y0: 1280, tense: 0.75, stretch: 1.5, catch: -1, rho: 0.25, speed: 222.5, rail: 0.5, band: "ice", flags: 17, catchLap: 3, catchIdx: 2, e: 0.5, gale: -1, gust: 0.2, crew: 3 });
  assert.equal(decodeRangeFarExt(new Uint8Array(40)), null); // too short: no state
  assert.equal(decodeRangeFarExt(null), null);
});
