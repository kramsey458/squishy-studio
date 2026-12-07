/**
 * Gate A of the still-camera room fit (client/src/camera_fit.js), with no WebGL.
 *
 * For six viewport sizes, the safe areas in fixtures/camera_safe_areas.json
 * were measured in the browser on the built web preview (HUD as shipped, the
 * tool hint pill and the money card reserved; tests/tools_mac/jobs/boop_framing.cjs).
 * Each of the 8 corners of the room box (the volume that Boop can reach) must
 * project inside the safe area with a margin of 8 px or more. The projection
 * here is three.js itself, with the camera set up as client/src/scene.js does
 * (lens shift by setViewOffset, pose through the orbit spherical, lookAt).
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  FIT_SETTINGS,
  ROOM_RULE,
  boxCorners,
  computeCameraFit,
  pickRoom,
  projectPoint,
  roomBox,
} from "../../client/src/camera_fit.js";
import * as THREE from "../../client/vendor/three/three.module.min.js";

const FIXTURE = JSON.parse(readFileSync(new URL("./fixtures/camera_safe_areas.json", import.meta.url), "utf8"));
const ROOM_MIN = FIXTURE.room.min;
const ROOM_MAX = FIXTURE.room.max;
const MARGIN = 8;

/** The camera exactly as StudioScene.applyFittedCamera() sets it. */
function sceneCamera(fit) {
  const w = fit.width;
  const h = fit.height;
  const cam = new THREE.PerspectiveCamera(40, w / h, 0.03, 20);
  cam.fov = fit.fovDeg;
  cam.near = fit.near;
  cam.far = fit.far;
  cam.setViewOffset(w, h, fit.viewOffset[0] * w, fit.viewOffset[1] * h, w, h);
  cam.updateProjectionMatrix();
  const target = new THREE.Vector3(...fit.target);
  const sph = new THREE.Spherical().setFromVector3(new THREE.Vector3(...fit.pos).sub(target));
  const pos = new THREE.Vector3().setFromSpherical(sph).add(target);
  cam.position.copy(pos);
  cam.lookAt(target);
  cam.updateMatrixWorld();
  return cam;
}

function toScreen(cam, p, w, h) {
  const v = new THREE.Vector3(p[0], p[1], p[2]).project(cam);
  return { x: (v.x * 0.5 + 0.5) * w, y: (-v.y * 0.5 + 0.5) * h, z: v.z };
}

function fitFor(size, room = { min: ROOM_MIN, max: ROOM_MAX }) {
  return computeCameraFit({
    roomMin: room.min,
    roomMax: room.max,
    width: size.width,
    height: size.height,
    safe: size.safe,
  });
}

test("fixture holds the six viewport sizes of the brief", () => {
  const got = FIXTURE.sizes.map((s) => `${s.width}x${s.height}`).sort();
  const want = ["390x844", "844x390", "768x1024", "1280x720", "1920x1080", "2560x1080"].sort();
  assert.deepEqual(got, want);
});

for (const size of FIXTURE.sizes) {
  test(`gate A ${size.width}x${size.height}: 8 room corners inside the safe area, margin >= ${MARGIN} px`, (t) => {
    const fit = fitFor(size);
    assert.ok(fit, "a fit exists");
    const cam = sceneCamera(fit);
    let minMargin = Infinity;
    for (const c of boxCorners(ROOM_MIN, ROOM_MAX)) {
      const s = toScreen(cam, c, size.width, size.height);
      assert.ok(s.z > -1 && s.z < 1, `corner ${c} is inside the depth range (ndc z ${s.z})`);
      const m = Math.min(s.x - size.safe.left, size.safe.right - s.x, s.y - size.safe.top, size.safe.bottom - s.y);
      minMargin = Math.min(minMargin, m);
      // The pure model and three.js agree.
      const p = projectPoint(c, fit);
      assert.ok(Math.abs(p.x - s.x) < 1e-6 && Math.abs(p.y - s.y) < 1e-6, `model = three.js at ${c}`);
    }
    t.diagnostic(`min corner margin ${minMargin.toFixed(3)} px, fov ${fit.fovDeg}, binding ${fit.binding}`);
    assert.ok(minMargin >= MARGIN - 1e-6, `min margin ${minMargin} px`);
    // The fit is tight: the binding corners sit on the margin (the camera is as close as the fit allows).
    assert.ok(minMargin <= MARGIN + 0.5, `fit is tight (${minMargin} px)`);
  });
}

test("gate D (model): Boop's standing height against the bound for any view of the whole room", (t) => {
  for (const size of FIXTURE.sizes) {
    const fit = fitFor(size);
    // Bound: Boop height / room extent on the binding axis, times the safe span (orthographic limit).
    assert.ok(fit.boopFrac <= fit.boopFracBound + 1e-9);
    assert.ok(fit.boopFrac >= 0.8 * fit.boopFracBound, `${size.width}x${size.height}: within 20% of the bound`);
    t.diagnostic(
      `${size.width}x${size.height}: Boop ${(fit.boopFrac * 100).toFixed(1)}% of the height ` +
        `(bound ${(fit.boopFracBound * 100).toFixed(1)}%, gate ${(FIT_SETTINGS.minBoopFrac * 100).toFixed(0)}%, binding ${fit.binding})`
    );
  }
});

test("the fit uses the room that the server sends, not fixed numbers", () => {
  const size = FIXTURE.sizes.find((s) => s.width === 1280);
  const room = { min: [-1.6, 0, -1.1], max: [1.4, 2.0, 0.9] };
  const fit = fitFor(size, room);
  assert.ok(fit);
  const cam = sceneCamera(fit);
  for (const c of boxCorners(room.min, room.max)) {
    const s = toScreen(cam, c, size.width, size.height);
    const m = Math.min(s.x - size.safe.left, size.safe.right - s.x, s.y - size.safe.top, size.safe.bottom - s.y);
    assert.ok(m >= MARGIN - 1e-6, `corner ${c}: margin ${m}`);
  }
  assert.ok(Math.abs(fit.pos[0] - -0.1) < 1e-9, "camera on the room's centre line");
});

test("same inputs give the same pose (a still camera between refits)", () => {
  const size = FIXTURE.sizes[0];
  const a = fitFor(size);
  const b = fitFor(size);
  assert.deepEqual(a.pos, b.pos);
  assert.deepEqual(a.target, b.target);
  assert.deepEqual(a.viewOffset, b.viewOffset);
});

test("no fit for an empty safe area (the scene keeps its old default pose)", () => {
  const fit = computeCameraFit({
    roomMin: ROOM_MIN,
    roomMax: ROOM_MAX,
    width: 400,
    height: 300,
    safe: { left: 0, top: 150, right: 400, bottom: 152 },
  });
  assert.equal(fit, null);
});

// ---------------------------------------------------------------------------
// The room rule (the room follows the screen): gates A2 and D2 in the model
// ---------------------------------------------------------------------------

function cornerMargins(fit, room, size) {
  const cam = sceneCamera(fit);
  let minMargin = Infinity;
  for (const c of boxCorners(room.min, room.max)) {
    const s = toScreen(cam, c, size.width, size.height);
    assert.ok(s.z > -1 && s.z < 1);
    minMargin = Math.min(minMargin, s.x - size.safe.left, size.safe.right - s.x, s.y - size.safe.top, size.safe.bottom - s.y);
  }
  return minMargin;
}

test("room rule: the default room is the protocol default (server/protocol.py room_box)", () => {
  assert.deepEqual(roomBox(ROOM_RULE.defaultWidth, ROOM_RULE.defaultHeight), { min: [-1.2, 0, -0.8], max: [1.2, 1.5, 0.8] });
  assert.deepEqual(roomBox(1.3, 2.6), { min: [-0.65, 0, -0.8], max: [0.65, 2.6, 0.8] });
  assert.deepEqual(FIXTURE.room, roomBox(2.4, 1.5));
});

for (const size of FIXTURE.sizes) {
  test(`room rule ${size.width}x${size.height}: the picked room, gate A2 with three.js`, (t) => {
    const pick = pickRoom({ width: size.width, height: size.height, safe: size.safe });
    assert.ok(pick, "a room exists");
    // Inside the limits, on the 0.1 m grid, depth 1.6 m, centred, floor at y = 0.
    const [w0, w1] = ROOM_RULE.widthRange;
    const [h0, h1] = ROOM_RULE.heightRange;
    assert.ok(pick.width >= w0 - 1e-9 && pick.width <= w1 + 1e-9);
    assert.ok(pick.height >= h0 - 1e-9 && pick.height <= h1 + 1e-9);
    assert.ok(Math.abs(pick.width * 10 - Math.round(pick.width * 10)) < 1e-9);
    assert.ok(Math.abs(pick.height * 10 - Math.round(pick.height * 10)) < 1e-9);
    assert.deepEqual({ min: pick.min, max: pick.max }, roomBox(pick.width, pick.height));
    if (size.width >= size.height) {
      assert.equal(pick.rule, "landscape");
      assert.deepEqual([pick.width, pick.height], [2.4, 1.5], "a landscape screen keeps the room of today");
    }
    // Gate A2: the 8 corners of the picked room inside the safe area, margin >= 8 px (three.js projection).
    const fit = fitFor(size, { min: pick.min, max: pick.max });
    const m = cornerMargins(fit, pick, size);
    assert.ok(m >= MARGIN - 1e-6 && m <= MARGIN + 0.5, `margin ${m}`);
    // Boop is as large as the limits allow: no room on the grid shows Boop more than 1 % larger.
    const def = fitFor(size);
    assert.ok(pick.boopFrac >= def.boopFrac - 1e-12, "never smaller than in the default room");
    assert.ok(pick.boopFrac >= pick.best.boopFrac * (1 - ROOM_RULE.tieFrac) - 1e-12);
    t.diagnostic(
      `room ${pick.width} x ${pick.height} m (${pick.rule}): Boop ${(pick.boopFrac * 100).toFixed(1)}% ` +
        `(default room ${(def.boopFrac * 100).toFixed(1)}%), corner margin ${m.toFixed(2)} px`
    );
  });
}

test("room rule: a portrait phone gets a narrow room and a larger Boop", () => {
  const phone = FIXTURE.sizes.find((s) => s.width === 390);
  const pick = pickRoom({ width: phone.width, height: phone.height, safe: phone.safe });
  const def = fitFor(phone);
  assert.equal(pick.rule, "portrait");
  assert.ok(pick.width < 2.0, `width ${pick.width}`);
  assert.ok(pick.boopFrac > def.boopFrac * 1.4, `Boop ${pick.boopFrac} against ${def.boopFrac} in the default room`);
});

test("room rule: with lower bars a portrait phone gets a taller room (the width binds at 1.3 m)", () => {
  const free = { left: 0, top: 0, right: 390, bottom: 844 };
  const pick = pickRoom({ width: 390, height: 844, safe: free });
  assert.equal(pick.width, 1.3);
  assert.ok(pick.height > 1.5, `height ${pick.height}`);
  const m = cornerMargins(fitFor({ width: 390, height: 844, safe: free }, pick), pick, { width: 390, height: 844, safe: free });
  assert.ok(m >= MARGIN - 1e-6);
});

test("room rule: same screen, same room (the pick is fixed for the session)", () => {
  const size = FIXTURE.sizes.find((s) => s.width === 768);
  const a = pickRoom({ width: size.width, height: size.height, safe: size.safe });
  const b = pickRoom({ width: size.width, height: size.height, safe: size.safe });
  assert.deepEqual([a.width, a.height, a.min, a.max], [b.width, b.height, b.min, b.max]);
});

test("room rule: a rotation refits the camera to the same room, all corners stay inside", () => {
  // Pick on the portrait phone, then fit that room on the landscape phone (no new room in a session).
  const portrait = FIXTURE.sizes.find((s) => s.width === 390);
  const landscape = FIXTURE.sizes.find((s) => s.width === 844);
  const pick = pickRoom({ width: portrait.width, height: portrait.height, safe: portrait.safe });
  const fit = fitFor(landscape, pick);
  assert.ok(fit);
  assert.ok(cornerMargins(fit, pick, landscape) >= MARGIN - 1e-6);
});
