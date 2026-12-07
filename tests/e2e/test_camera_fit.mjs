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

import { FIT_SETTINGS, boxCorners, computeCameraFit, projectPoint } from "../../client/src/camera_fit.js";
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
