// The room builder of the play room (docs/PROTOCOL.md section 11): the side scroll
// limits (speed, acceleration, no jump), the gestures that make pieces, the pick
// of a piece and a handle, the room size steps, the save and the reload, the 3D
// pieces, and the build controller on a stub page (no browser).
import test from "node:test";
import assert from "node:assert/strict";

import * as THREE from "../../client/vendor/three/three.module.min.js";
import {
  CLICK_DRAG_M,
  FALLBACK_KINDS,
  PIECE_UI,
  SAVE_KEY,
  buildSaveFromScene,
  clampToRoom,
  dragHandle,
  handleAt,
  handlePoints,
  isEmptySave,
  nearestStep,
  parseSave,
  pieceAt,
  pieceEnds,
  pieceFromDrag,
  segmentAngle,
  sizeSteps,
} from "../../client/src/room_build_logic.js";
import { RoomPieces, pieceIdOfParty } from "../../client/src/room_pieces.js";
import { SCROLL_SETTINGS, SideScroll, easeAxis } from "../../client/src/side_scroll_logic.js";

const START_MIN = [-1.2, 0, -0.8];
const START_MAX = [1.2, 1.5, 0.8];
const near = (a, b, eps = 1e-6) => Math.abs(a - b) <= eps;

function room(wFactor, hFactor = 1) {
  const w = 2.4 * wFactor;
  return { min: [-w / 2, 0, -0.8], max: [w / 2, 1.5 * hFactor, 0.8] };
}

/** Run a scroll for n frames and check the speed, the acceleration and the step of each frame. */
function runChecked(sc, frames, dt, boopAt, followAllowed = true, inside = true) {
  const s = SCROLL_SETTINGS;
  let prevV = [sc.vx, sc.vy];
  let prev = [sc.x, sc.y];
  let maxStep = 0;
  let maxSpeed = 0;
  let maxDv = 0;
  for (let i = 0; i < frames; i++) {
    const boop = typeof boopAt === "function" ? boopAt(i) : boopAt;
    sc.step(dt, boop, followAllowed);
    const step = Math.hypot(sc.x - prev[0], sc.y - prev[1]);
    const speed = Math.hypot(sc.vx, sc.vy);
    const dv = Math.max(Math.abs(sc.vx - prevV[0]), Math.abs(sc.vy - prevV[1]));
    maxStep = Math.max(maxStep, step);
    maxSpeed = Math.max(maxSpeed, speed);
    maxDv = Math.max(maxDv, dv);
    prev = [sc.x, sc.y];
    prevV = [sc.vx, sc.vy];
    if (inside) assert.ok(sc.x >= sc.minX - 1e-9 && sc.x <= sc.maxX + 1e-9, `x ${sc.x} inside the limits`);
  }
  const vMaxFollow = s.followSpeedViews * sc.viewW;
  const vMaxManual = s.manualSpeedViews * sc.viewW;
  return { maxStep, maxSpeed, maxDv, vMaxFollow, vMaxManual };
}

// ---------------------------------------------------------------------------
// The side scroll
// ---------------------------------------------------------------------------

test("scroll limits: a start room has no scroll; a wider and taller room gives the spare room", () => {
  const sc = new SideScroll();
  sc.setLimits(2.4, 1.5, START_MIN, START_MAX);
  assert.equal(sc.active, false);
  const r = room(4, 3);
  sc.setLimits(2.4, 1.5, r.min, r.max);
  assert.equal(sc.active, true);
  assert.ok(near(sc.minX, -3.6) && near(sc.maxX, 3.6), `x limits ${sc.minX}..${sc.maxX}`);
  assert.ok(near(sc.minY, 0) && near(sc.maxY, 3.0), `y limits ${sc.minY}..${sc.maxY}`);
  // A view window wider than the room (a very wide screen): no x scroll.
  const r2 = room(2);
  sc.setLimits(5.0, 1.5, r2.min, r2.max);
  assert.ok(near(sc.minX, 0) && near(sc.maxX, 0));
});

test("scroll follow: Boop inside the dead zone does not move the view", () => {
  const sc = new SideScroll();
  const r = room(8);
  sc.setLimits(2.4, 1.5, r.min, r.max);
  const dz = 2.4 * SCROLL_SETTINGS.deadZoneX;
  const res = runChecked(sc, 300, 1 / 60, (i) => [Math.sin(i * 0.1) * dz * 0.95, 0.4]);
  assert.equal(sc.x, 0);
  assert.equal(res.maxStep, 0);
});

test("scroll follow: Boop far away at once: the view eases there with no jump and in the speed limit", () => {
  for (const dt of [1 / 144, 1 / 60, 1 / 30, 0.1]) {
    const sc = new SideScroll();
    const r = room(8);
    sc.setLimits(2.4, 1.5, r.min, r.max);
    const res = runChecked(sc, Math.ceil(12 / dt), dt, [9.0, 0.4]);
    const aMax = SCROLL_SETTINGS.followAccelViews * sc.viewW;
    assert.ok(res.maxSpeed <= res.vMaxFollow + 1e-9, `speed ${res.maxSpeed} <= ${res.vMaxFollow} (dt ${dt})`);
    assert.ok(res.maxStep <= res.vMaxFollow * dt + 1e-9, `step ${res.maxStep} (dt ${dt})`);
    assert.ok(res.maxDv <= aMax * dt + 1e-9, `speed change ${res.maxDv} <= ${aMax * dt} (dt ${dt})`);
    // It arrives: Boop is at the edge of the dead zone (or the view at the room end), and it is at rest.
    const want = Math.min(sc.maxX, 9.0 - 2.4 * SCROLL_SETTINGS.deadZoneX);
    assert.ok(near(sc.x, want, 1e-3), `x ${sc.x} -> ${want}`);
    assert.ok(sc.atRest, "at rest");
  }
});

test("scroll follow: a Boop that flips from end to end each frame cannot shake the view", () => {
  const sc = new SideScroll();
  const r = room(8);
  sc.setLimits(2.4, 1.5, r.min, r.max);
  const dt = 1 / 60;
  const aMax = SCROLL_SETTINGS.followAccelViews * sc.viewW;
  const res = runChecked(sc, 600, dt, (i) => [i % 2 ? 9 : -9, i % 3 ? 3 : 0.2]);
  assert.ok(res.maxDv <= aMax * dt + 1e-9, `speed change ${res.maxDv}`);
  assert.ok(res.maxSpeed <= res.vMaxFollow + 1e-9);
  assert.ok(res.maxStep < 0.01, `largest step in one frame ${res.maxStep} m`);
});

test("scroll follow: uneven frame times and a Boop that jumps about: speed and acceleration stay in the limits", () => {
  let seed = 12345;
  const rand = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };
  const sc = new SideScroll();
  const r = room(8, 3);
  sc.setLimits(2.4, 1.5, r.min, r.max);
  const vMax = SCROLL_SETTINGS.followSpeedViews * 2.4;
  const aMax = SCROLL_SETTINGS.followAccelViews * 2.4;
  let boop = [0, 0.4];
  let t = 0;
  let nextJump = 1.5;
  let worstDv = 0;
  let worstStep = 0;
  for (let i = 0; i < 20000; i++) {
    const dt = 1 / 144 + rand() * (1 / 20 - 1 / 144);
    t += dt;
    if (t > nextJump) {
      nextJump += 1.5;
      boop = [(rand() * 2 - 1) * 9.5, rand() * 4.4];
    }
    const [px, py, pvx, pvy] = [sc.x, sc.y, sc.vx, sc.vy];
    sc.step(dt, boop, true);
    worstDv = Math.max(worstDv, Math.abs(sc.vx - pvx) / (aMax * dt), Math.abs(sc.vy - pvy) / (aMax * dt));
    worstStep = Math.max(worstStep, (Math.abs(sc.x - px) - SCROLL_SETTINGS.arriveM) / (vMax * dt));
    assert.ok(Math.abs(sc.vx) <= vMax + 1e-9 && Math.abs(sc.vy) <= vMax + 1e-9);
  }
  assert.ok(worstDv <= 1 + 1e-6, `speed change ${worstDv} of the limit`);
  assert.ok(worstStep <= 1 + 1e-6, `step ${worstStep} of the limit`);
});

test("scroll manual: wheel goals ease in the manual limits and stop on the goal; Boop does not pull the view", () => {
  const sc = new SideScroll();
  const r = room(4, 2);
  sc.setLimits(2.4, 1.5, r.min, r.max);
  const dt = 1 / 60;
  sc.scrollBy(1.0);
  sc.scrollBy(1.0);
  sc.scrollBy(10.0); // past the end: the goal is clamped
  assert.equal(sc.mode, "manual");
  assert.ok(near(sc.goalX, sc.maxX));
  const aMax = SCROLL_SETTINGS.manualAccelViews * sc.viewW;
  const res = runChecked(sc, 240, dt, [-4, 0.4]);
  assert.ok(res.maxSpeed <= res.vMaxManual + 1e-9);
  assert.ok(res.maxDv <= aMax * dt + 1e-9);
  assert.ok(near(sc.x, sc.maxX, 1e-9), `x ${sc.x}`);
  assert.ok(sc.atRest);
  // Back to follow: the view eases back to Boop.
  sc.follow();
  runChecked(sc, 600, dt, [-4, 0.4]);
  assert.ok(near(sc.x, -4 + 2.4 * SCROLL_SETTINGS.deadZoneX, 1e-3), `x ${sc.x}`);
});

test("scroll: a hand drag moves with the hand inside the limits", () => {
  const sc = new SideScroll();
  const r = room(2);
  sc.setLimits(2.4, 1.5, r.min, r.max);
  sc.dragBy(0.5);
  assert.ok(near(sc.x, 0.5) && sc.atRest);
  sc.dragBy(5);
  assert.ok(near(sc.x, sc.maxX));
  sc.step(1 / 60, [-2, 0.4], true);
  assert.ok(near(sc.x, sc.maxX), "a manual view stays where the hand put it");
});

test("scroll: a smaller room eases the view back inside, with no cut", () => {
  const sc = new SideScroll();
  let r = room(8);
  sc.setLimits(2.4, 1.5, r.min, r.max);
  sc.scrollTo(20.0);
  runChecked(sc, 400, 1 / 60, null);
  assert.ok(near(sc.x, sc.maxX));
  const before = sc.x;
  r = room(1);
  sc.setLimits(2.4, 1.5, r.min, r.max);
  assert.equal(sc.x, before, "the room change does not move the view at once");
  let prevX = sc.x;
  const res = runChecked(sc, 900, 1 / 60, (i) => {
    assert.ok(sc.x <= prevX + 1e-12, "it only moves back toward the room");
    prevX = sc.x;
    return [0, 0.4];
  }, true, false);
  assert.ok(near(sc.x, 0, 1e-3), `x ${sc.x}`);
  assert.ok(res.maxStep <= SCROLL_SETTINGS.manualSpeedViews * 2.4 / 60 + 1e-9, `step ${res.maxStep}`);
});

test("easeAxis never passes its goal and stops on it", () => {
  let x = 0;
  let v = 0;
  let maxX = -Infinity;
  for (let i = 0; i < 2000; i++) {
    ({ x, v } = easeAxis(x, v, 1.0, 1 / 60, 3, 7));
    maxX = Math.max(maxX, x);
  }
  assert.ok(maxX <= 1.0 + 1e-12, `max ${maxX}`);
  assert.equal(x, 1.0);
  assert.equal(v, 0);
  // Moving fast the wrong way: it slows down within its acceleration, then comes back.
  ({ x, v } = easeAxis(0, -3, 1.0, 1 / 60, 3, 7));
  assert.ok(near(v, -3 + 7 / 60, 1e-9));
});

// ---------------------------------------------------------------------------
// Gestures, pick, handles
// ---------------------------------------------------------------------------

test("each tray piece has a click shape and a drag shape", () => {
  // The fan and the pad come from the toy box (TOYS): PIECES keeps what is not a toy
  assert.deepEqual(
    PIECE_UI.map((u) => u.kind),
    ["plank", "peg", "spikes"]
  );
  for (const ui of PIECE_UI) {
    const k = FALLBACK_KINDS[ui.kind];
    const click = pieceFromDrag(ui.kind, [0.3, 0.5], [0.31, 0.5]);
    assert.equal(click.kind, ui.kind);
    if (ui.kind === "peg") {
      assert.deepEqual(click.pos, [0.31, 0.5]);
      assert.equal(click.length, 0);
    } else {
      assert.deepEqual(click.pos, [0.3, 0.5], ui.kind);
      assert.equal(click.angle, 0);
      assert.equal(click.length, k.d);
    }
  }
});

test("a drawn segment starts at the press point, snaps to level and upright, and keeps its length range", () => {
  const level = pieceFromDrag("plank", [0, 1], [1.0, 1.03]);
  assert.equal(level.angle, 0, "within 4 degrees: level");
  assert.ok(near(level.pos[0], 0.5, 1e-3) && near(level.pos[1], 1, 1e-4), `pos ${level.pos}`);
  const [a0] = pieceEnds(level);
  assert.ok(near(a0[0], 0, 1e-3) && near(a0[1], 1, 1e-3), "the press point is an end");
  const up = pieceFromDrag("pad", [0, 0.2], [0.01, 1.0]);
  assert.ok(near(Math.abs(up.angle), Math.PI / 2, 1e-4));
  // Right to left: the piece still grows from the press point.
  const back = pieceFromDrag("spikes", [1, 0.5], [0.2, 0.9]);
  const ends = pieceEnds(back);
  const nearPress = ends.some((e) => Math.hypot(e[0] - 1, e[1] - 0.5) < 1e-3);
  assert.ok(nearPress, "an end at the press point");
  assert.ok(near(segmentAngle(back.angle), back.angle));
  // Longer than the kind allows: held at the longest.
  const long = pieceFromDrag("pad", [0, 0.5], [9, 0.5]);
  assert.equal(long.length, FALLBACK_KINDS.pad.hi);
  // With Shift: steps of 15 degrees.
  const s = pieceFromDrag("plank", [0, 0], [1, 0.3], FALLBACK_KINDS, { shift: true });
  assert.ok(near(s.angle, Math.PI / 12, 1e-4), `angle ${s.angle}`);
});

test("a fan blows along the drag (a click: up)", () => {
  const click = pieceFromDrag("fan", [0, 0.2], [0, 0.2]);
  assert.equal(click.angle, 0);
  const right = pieceFromDrag("fan", [0, 0.2], [1, 0.2]);
  // The jet is n = (-sin a, cos a).
  assert.ok(near(-Math.sin(right.angle), 1, 1e-3) && near(Math.cos(right.angle), 0, 1e-3), `angle ${right.angle}`);
  const [, aim] = handlePoints(right);
  assert.ok(aim[0] > right.pos[0] + 0.2, "the aim handle is on the jet side");
});

test("pick: the nearest piece within the slack; an off piece is not picked", () => {
  const pieces = [
    { id: 1, kind: "plank", pos: [0, 0.5], angle: 0, length: 1, on: true },
    { id: 2, kind: "peg", pos: [0.6, 0.5], angle: 0, length: 0, on: true },
    { id: 3, kind: "pad", pos: [0, 1.2], angle: 0, length: 1, on: false },
  ];
  assert.equal(pieceAt(pieces, [0.2, 0.53], 0.01).id, 1);
  assert.equal(pieceAt(pieces, [0.6, 0.54], 0.01).id, 2, "the peg is nearer than the plank end");
  assert.equal(pieceAt(pieces, [0, 1.2], 0.05), null, "off");
  assert.equal(pieceAt(pieces, [0, 0.9], 0.05), null, "empty space");
});

test("handles: an end moves and the other end stays; a fan turns", () => {
  const p = { id: 1, kind: "plank", pos: [0, 0.5], angle: 0, length: 1 };
  const [e0, e1] = handlePoints(p);
  assert.equal(handleAt(p, [e1[0] + 0.005, e1[1]], 0.02), 1);
  assert.equal(handleAt(p, [0, 0.5], 0.02), -1);
  const moved = dragHandle(p, 1, [0.5, 1.5]);
  const ends = pieceEnds({ ...p, ...moved });
  const keeps = ends.some((e) => Math.hypot(e[0] - e0[0], e[1] - e0[1]) < 1e-3);
  assert.ok(keeps, "end 0 stays");
  assert.ok(ends.some((e) => Math.hypot(e[0] - 0.5, e[1] - 1.5) < 1e-3), "end 1 at the pointer");
  // A tiny drag onto the fixed end changes nothing.
  assert.deepEqual(dragHandle(p, 1, [e0[0] + CLICK_DRAG_M * 0.5, e0[1]]).length, p.length);
  const fan = { id: 2, kind: "fan", pos: [0, 0.3], angle: 0, length: 0.24 };
  const turned = dragHandle(fan, 1, [-1, 0.3]);
  assert.ok(near(-Math.sin(turned.angle), -1, 1e-3), `fan aims left: ${turned.angle}`);
  assert.deepEqual(turned.pos, fan.pos);
});

test("a point is held inside the live room", () => {
  const r = room(2);
  assert.deepEqual(clampToRoom([9, -1], r), [r.max[0] - 0.02, 0.02]);
  assert.deepEqual(clampToRoom([0.1, 0.2], null), [0.1, 0.2]);
});

test("room size steps: 1, 2, 4, 8 times wide and 1, 2, 3 times high, under the server limits", () => {
  const s = sizeSteps(2.4, 1.5, 19.2, 4.5);
  assert.deepEqual(s.widths.map((w) => w.factor), [1, 2, 4, 8]);
  assert.deepEqual(s.widths.map((w) => w.value), [2.4, 4.8, 9.6, 19.2]);
  assert.deepEqual(s.heights.map((h) => h.factor), [1, 2, 3]);
  assert.deepEqual(s.heights.map((h) => h.value), [1.5, 3, 4.5]);
  const small = sizeSteps(2.4, 1.5, 10, 3.2);
  assert.deepEqual(small.widths.map((w) => w.factor), [1, 2, 4]);
  assert.deepEqual(small.heights.map((h) => h.factor), [1, 2]);
  assert.equal(nearestStep(s.widths, 9.58).factor, 4);
});

// ---------------------------------------------------------------------------
// Save and reload
// ---------------------------------------------------------------------------

test("save: a round trip keeps the room and the pieces; a start room with no pieces is empty", () => {
  const r = room(4, 2);
  const pieces = [
    { id: 4, kind: "plank", pos: [1.5, 0.8], angle: 0.2, length: 1.6, on: true },
    { id: 7, kind: "fan", pos: [-2.0, 0.12], angle: -0.5, length: 0.24, on: true },
  ];
  const save = buildSaveFromScene({ room: r, pieces });
  const back = parseSave(JSON.stringify(save));
  assert.deepEqual(back.room, { width: 9.6, height: 3 });
  assert.deepEqual(back.pieces, [
    { kind: "plank", pos: [1.5, 0.8], angle: 0.2, length: 1.6 },
    { kind: "fan", pos: [-2.0, 0.12], angle: -0.5, length: 0.24 },
  ]);
  assert.equal(isEmptySave(back, 2.4, 1.5), false);
  const empty = parseSave(JSON.stringify(buildSaveFromScene({ room: room(1), pieces: [] })));
  assert.equal(isEmptySave(empty, 2.4, 1.5), true);
});

test("save: broken data gives null or drops the bad pieces", () => {
  assert.equal(parseSave(null), null);
  assert.equal(parseSave("{not json"), null);
  assert.equal(parseSave(JSON.stringify({ v: 2, room: { width: 4, height: 2 } })), null);
  const mixed = parseSave(
    JSON.stringify({
      v: 1,
      room: { width: "wide", height: 2 },
      pieces: [
        { kind: "plank", pos: [0, 1] },
        { kind: "peg", pos: [NaN, 1] },
        { kind: "pad", pos: [1, 2, 3] },
        "junk",
        { kind: "fan", pos: [0.5, 0.2], angle: "x", length: 0.24 },
      ],
    })
  );
  assert.equal(mixed.room, null);
  assert.deepEqual(mixed.pieces, [
    { kind: "plank", pos: [0, 1], angle: 0, length: 0 },
    { kind: "fan", pos: [0.5, 0.2], angle: 0, length: 0.24 },
  ]);
});

// ---------------------------------------------------------------------------
// The 3D pieces
// ---------------------------------------------------------------------------

test("3D pieces: one mesh group per piece, a change rebuilds only that piece, a ghost, and an impact", () => {
  const scene3 = new THREE.Scene();
  const rp = new RoomPieces(scene3);
  rp.setDepth(-0.8, 0.8);
  assert.ok(rp.frontZ > 0.78 && rp.frontZ < 0.8);
  // Each kind: the builder's fan and pad of an old save also still draw
  const pieces = ["plank", "peg", "spikes", "pad", "fan"].map((kind, i) => ({
    id: i + 1,
    kind,
    pos: [i * 0.4 - 0.8, 0.6],
    angle: 0,
    length: FALLBACK_KINDS[kind].d,
    on: true,
  }));
  rp.sync(pieces, FALLBACK_KINDS);
  const countMeshes = () => {
    let n = 0;
    scene3.traverse((o) => {
      if (o.isMesh || o.isInstancedMesh || o.isLineSegments) n++;
    });
    return n;
  };
  const n0 = countMeshes();
  assert.ok(n0 >= pieces.length, `meshes ${n0}`);
  rp.sync(pieces, FALLBACK_KINDS);
  assert.equal(countMeshes(), n0, "the same pieces: nothing new");
  rp.setSelected(1);
  rp.setHover(2);
  rp.setGhost({ kind: "plank", pos: [0, 1], angle: 0.3, length: 1 }, true);
  rp.setGhost(null);
  rp.onImpact(4, 12);
  for (let i = 0; i < 30; i++) rp.update(1 / 60);
  rp.sync([], FALLBACK_KINDS);
  rp.setSelected(-1);
  rp.setHover(-1);
  let left = 0;
  scene3.traverse((o) => {
    if ((o.isMesh || o.isInstancedMesh) && o.visible && o.parent?.visible !== false) left++;
  });
  assert.equal(left, 0, "no piece meshes after the room is clear");
  rp.dispose();
});

test("party codes of pieces map back to the piece id", () => {
  assert.equal(pieceIdOfParty(0x10000000 | (256 + 7)), 7);
  assert.equal(pieceIdOfParty(0x10000000 | (256 + 0)), 0);
  assert.equal(pieceIdOfParty(3), -1);
  assert.equal(pieceIdOfParty(0x10000000 | 5), -1);
});

// ---------------------------------------------------------------------------
// The controller on a stub page
// ---------------------------------------------------------------------------

/** A stub page: window listeners, localStorage, a canvas, a scene with a straight-on view. */
function stubPage(store = new Map()) {
  const listeners = {};
  const win = {
    innerHeight: 720,
    innerWidth: 1280,
    localStorage: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    },
    addEventListener(type, fn, opts) {
      (listeners[type] ||= []).push({ fn, capture: Boolean(opts?.capture) });
    },
  };
  globalThis.window = win;
  // 1 px = 5 mm, the view centre (640, 360) at the world point (0, 0.75), shifted by the scroll.
  const canvas = {
    style: {},
    getBoundingClientRect: () => ({ left: 0, top: 0, right: 1280, bottom: 720, width: 1280, height: 720 }),
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  const scene = {
    canvas,
    scene: new THREE.Scene(),
    roomMin: START_MIN.slice(),
    roomMax: START_MAX.slice(),
    viewMin: START_MIN.slice(),
    viewMax: START_MAX.slice(),
    scrollX: 0,
    scrollY: 0,
    _hasComPos: true,
    _comPos: new Float32Array([0, 0.4, 0]),
    derivedComSpeed: 0,
    scrolls: [],
    setScroll(x, y) {
      this.scrollX = x;
      this.scrollY = y;
      this.scrolls.push([x, y]);
    },
    setLiveRoom(min, max) {
      const same = min.every((v, i) => v === this.roomMin[i]) && max.every((v, i) => v === this.roomMax[i]);
      this.roomMin = min.slice();
      this.roomMax = max.slice();
      return !same;
    },
    getRayFromClientPoint(cx, cy) {
      const x = (cx - 640) * 0.005 + this.scrollX;
      const y = (360 - cy) * 0.005 + 0.75 + this.scrollY;
      return { origin: [x, y, 5], dir: [0, 0, -1], camForward: [0, 0, -1] };
    },
    projectToScreen(x, y) {
      return { x: (x - this.scrollX) / 0.005 + 640, y: 360 - (y - 0.75 - this.scrollY) / 0.005 };
    },
  };
  const sent = [];
  const connection = {
    seq: 0,
    onHello: null,
    onScene: null,
    onReply: null,
    sendCommand(payload) {
      this.seq += 1;
      const seq = this.seq;
      sent.push({ seq, ...payload });
      return Promise.resolve({ seq, ok: true, result: payload.cmd === "place_piece" ? { id: 100 + seq } : {} });
    },
  };
  const hud = { renders: 0, _renderTools() { this.renders++; }, _updateToolHint() {}, showToolHintText() {} };
  const state = { onEvent: null };
  const input = { buttons: 0 };
  const fire = (type, ev) => {
    for (const l of listeners[type] || []) l.fn(ev);
  };
  const ptr = (type, x, y, extra = {}) => {
    const ev = {
      type,
      target: canvas,
      clientX: x,
      clientY: y,
      button: 0,
      pointerId: 1,
      shiftKey: false,
      cancelable: true,
      stopped: false,
      stopPropagation() {
        this.stopped = true;
      },
      preventDefault() {},
      ...extra,
    };
    fire(type, ev);
    return ev;
  };
  return { win, store, canvas, scene, sent, connection, hud, state, input, fire, ptr };
}

async function mountOn(page) {
  const { mountRoomBuild } = await import("../../client/src/room_build.js");
  return mountRoomBuild({
    connection: page.connection,
    state: page.state,
    scene: page.scene,
    hud: page.hud,
    input: page.input,
  });
}

const HELLO = { room: { min: START_MIN, max: START_MAX } };
function sceneMsg(r, pieces = []) {
  return { room: { ...r, max_width: 19.2, max_height: 4.5, max_pieces: 120, kinds: FALLBACK_KINDS }, pieces };
}

test("controller: draw a plank, move it, remove it with a right-click, all with the mouse", async () => {
  const page = stubPage();
  const api = await mountOn(page);
  page.connection.onHello(HELLO);
  page.connection.onScene(sceneMsg(room(1)));
  api.enter();
  assert.equal(api.getState().building, true);

  // Drag from (0, 0.75) to (1.0, 0.75) in the world: 200 px to the right.
  const down = page.ptr("pointerdown", 640, 360);
  assert.equal(down.stopped, true, "the play tools do not see a build press");
  page.ptr("pointermove", 740, 360);
  page.ptr("pointerup", 840, 360);
  const place = page.sent.find((c) => c.cmd === "place_piece");
  assert.ok(place, "a place_piece command");
  assert.equal(place.kind, "plank");
  assert.equal(place.angle, 0);
  assert.ok(near(place.length, 1.0, 1e-3) && near(place.pos[0], 0.5, 1e-3) && near(place.pos[1], 0.75, 1e-3));

  // The server answers with SCENE: the piece is there.
  const plank = { id: 101, kind: "plank", pos: place.pos, angle: 0, length: place.length, on: true };
  page.connection.onScene(sceneMsg(room(1), [plank]));
  // Drag the plank by 0.2 m up.
  page.sent.length = 0;
  page.ptr("pointerdown", 740, 360);
  page.ptr("pointermove", 740, 340);
  page.ptr("pointermove", 740, 320);
  page.ptr("pointerup", 740, 320);
  const moves = page.sent.filter((c) => c.cmd === "move_piece");
  assert.ok(moves.length >= 1, "move_piece sent");
  const last = moves[moves.length - 1];
  assert.equal(last.id, 101);
  assert.ok(near(last.pos[1], 0.95, 1e-3), `last y ${last.pos[1]}`);

  // Right-click on the plank: removed.
  page.sent.length = 0;
  page.ptr("pointerdown", 700, 360, { button: 2 });
  assert.deepEqual(
    page.sent.map((c) => [c.cmd, c.id]),
    [["remove_piece", 101]]
  );

  // Keys: 2 picks the peg, Escape leaves build mode.
  page.fire("keydown", { key: "2", target: null, stopPropagation() {}, preventDefault() {} });
  assert.equal(api.getState().kind, "peg");
  page.fire("keydown", { key: "Escape", target: null, stopPropagation() {}, preventDefault() {} });
  assert.equal(api.getState().building, false);
  // Out of build mode, a press goes to the play tools.
  const play = page.ptr("pointerdown", 640, 360);
  assert.equal(play.stopped, false);
});

test("controller: the build is saved and a reload restores it", async () => {
  const store = new Map();
  let page = stubPage(store);
  await mountOn(page);
  page.connection.onHello(HELLO);
  const pieces = [{ id: 3, kind: "pad", pos: [2.0, 0.1], angle: 0, length: 0.4, on: true }];
  page.connection.onScene(sceneMsg(room(4), pieces));
  const saved = JSON.parse(store.get(SAVE_KEY));
  assert.deepEqual(saved.room, { width: 9.6, height: 1.5 });
  assert.equal(saved.pieces.length, 1);

  // A reload: a new page with the same storage.
  page = stubPage(store);
  await mountOn(page);
  page.connection.onHello(HELLO);
  const restore = page.sent.find((c) => c.cmd === "restore_build");
  assert.ok(restore, "restore_build sent");
  assert.deepEqual(restore.room, { width: 9.6, height: 1.5 });
  assert.deepEqual(restore.pieces, [{ kind: "pad", pos: [2.0, 0.1], angle: 0, length: 0.4 }]);
  // A second HELLO (a reconnect) does not restore again.
  page.sent.length = 0;
  page.connection.onHello(HELLO);
  assert.equal(page.sent.filter((c) => c.cmd === "restore_build").length, 0);

  // Back to the start room with no pieces: the save is removed.
  await Promise.resolve();
  await Promise.resolve();
  page.connection.onScene(sceneMsg(room(1), []));
  assert.equal(store.has(SAVE_KEY), false);
});

test("controller: in a wide room the view follows Boop with no jump; the wheel scrolls; Ctrl + wheel does not", async () => {
  const page = stubPage();
  const api = await mountOn(page);
  page.connection.onHello(HELLO);
  page.connection.onScene(sceneMsg(room(8)));
  let t = 1000;
  api.update(t);
  assert.equal(api.getState().scroll.active, true);
  // Boop goes far to the right at once.
  page.scene._comPos[0] = 8.5;
  const xs = [];
  for (let i = 0; i < 600; i++) {
    t += 1000 / 60;
    api.update(t);
    xs.push(page.scene.scrollX);
  }
  const vMax = SCROLL_SETTINGS.followSpeedViews * api.getState().scroll.maxX; // a bound well above
  let maxStep = 0;
  for (let i = 1; i < xs.length; i++) maxStep = Math.max(maxStep, Math.abs(xs[i] - xs[i - 1]));
  const viewW = api.getState().view.w;
  assert.ok(maxStep <= SCROLL_SETTINGS.followSpeedViews * viewW / 60 + 1e-9, `step ${maxStep} (vMax ${vMax})`);
  assert.ok(xs[xs.length - 1] > 6, `the view went along: ${xs[xs.length - 1]}`);

  // The wheel sets a goal to the left; Ctrl + wheel goes to the zoom (not stopped here).
  const wheel = { type: "wheel", target: page.canvas, deltaX: 0, deltaY: -400, deltaMode: 0, ctrlKey: false, shiftKey: false, cancelable: true, stopped: false, stopPropagation() { this.stopped = true; }, preventDefault() {} };
  page.fire("wheel", wheel);
  assert.equal(wheel.stopped, true);
  assert.equal(api.getState().scroll.mode, "manual");
  const zoom = { ...wheel, ctrlKey: true, stopped: false };
  page.fire("wheel", zoom);
  assert.equal(zoom.stopped, false);
  const before = page.scene.scrollX;
  for (let i = 0; i < 120; i++) {
    t += 1000 / 60;
    api.update(t);
  }
  assert.ok(page.scene.scrollX < before - 0.5, `the wheel moved the view left: ${before} -> ${page.scene.scrollX}`);
  // In a start-size room the wheel stays the zoom.
  page.connection.onScene(sceneMsg(room(1)));
  for (let i = 0; i < 400; i++) {
    t += 1000 / 60;
    api.update(t);
  }
  const w2 = { ...wheel, stopped: false };
  page.fire("wheel", w2);
  assert.equal(w2.stopped, false);
  assert.ok(near(page.scene.scrollX, 0, 1e-3), `the view is back in the start room: ${page.scene.scrollX}`);
});

test("controller: a piece impact squashes that piece only, from either party", async () => {
  const page = stubPage();
  await mountOn(page);
  page.connection.onHello(HELLO);
  page.connection.onScene(sceneMsg(room(1), [{ id: 9, kind: "pad", pos: [0, 0.1], angle: 0, length: 0.4, on: true }]));
  // An impact event of Boop (a = 0) on piece 9.
  page.state.onEvent({ type: 1, a: 0, b: 0x10000000 | (256 + 9), magnitude: 8 });
  page.state.onEvent({ type: 11, a: 0x10000000 | (256 + 9), b: 5, magnitude: 3 });
  page.state.onEvent({ type: 1, a: 0, b: 2, magnitude: 8 }); // not a piece: nothing
});
