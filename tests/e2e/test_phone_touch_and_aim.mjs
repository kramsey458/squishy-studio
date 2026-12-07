// Unit tests for phone touch picking, flick velocity, trauma-synced hit vibration,
// prop aim/ballistic arc math, and LocalHub visibility messages.
import test from "node:test";
import assert from "node:assert/strict";

import { InputController } from "../../client/src/input.js";
import { LocalHub } from "../../client/src/local_socket.js";
import { MARKER_KIND } from "../../client/src/protocol.js";
import {
  HitVibrationController,
  PROP_RADII,
  PROP_THROW_SPEEDS,
  computeBallisticArc,
  computeCameraSideSpawnPoint,
  computeTapThrowVelocity,
  computeTouchFlickVelocity,
  computeTouchPickRadiusPx,
  pickNearestTouchVertex,
} from "../../client/src/touch_haptics.js";

test("computeTouchPickRadiusPx scales with viewport and stays within 32..64 px", () => {
  const phonePortrait = computeTouchPickRadiusPx(390, 844);
  const phoneLandscape = computeTouchPickRadiusPx(844, 390);
  const tablet = computeTouchPickRadiusPx(768, 1024);
  const tiny = computeTouchPickRadiusPx(240, 320);

  assert.equal(phonePortrait, phoneLandscape);
  assert.ok(phonePortrait >= 40 && phonePortrait <= 48, `phone radius ${phonePortrait}`);
  assert.equal(tablet, 64);
  assert.equal(tiny, 32);
});

test("pickNearestTouchVertex: direct hit prefers front vertex; fat-finger picks nearest within radius", () => {
  // 4 vertices:
  // 0: at screen (200, 300), back (z = 0.8)
  // 1: at screen (202, 301), front (z = 0.2)
  // 2: at screen (230, 300), parked (piece = 0xffff)
  // 3: at screen (235, 300), live edge vertex (z = 0.5)
  const pos = new Float32Array([
    200, 300, 0.8,
    202, 301, 0.2,
    230, 300, 0.1,
    235, 300, 0.5,
  ]);
  const piece = new Uint16Array([0, 0, 0xffff, 0]);
  const projectFn = (x, y, z) => ({ x, y, z });

  // Direct hit near (200, 300) prefers front vertex 1 over back vertex 0
  const direct = pickNearestTouchVertex({
    clientX: 200,
    clientY: 300,
    radiusPx: 43,
    nVerts: 4,
    pos,
    piece,
    projectFn,
  });
  assert.ok(direct);
  assert.equal(direct.vertex, 1);
  assert.equal(direct.direct, true);

  // Fat-finger touch 25 px right of vertex 3 skips parked vertex 2 and grabs vertex 3
  const halo = pickNearestTouchVertex({
    clientX: 260,
    clientY: 300,
    radiusPx: 43,
    nVerts: 4,
    pos,
    piece,
    projectFn,
  });
  assert.ok(halo);
  assert.equal(halo.vertex, 3);
  assert.equal(halo.direct, false);
  assert.ok(Math.abs(halo.distPx - 25) < 1e-3);

  // Far touch outside radius returns null
  const miss = pickNearestTouchVertex({
    clientX: 350,
    clientY: 300,
    radiusPx: 43,
    nVerts: 4,
    pos,
    piece,
    projectFn,
  });
  assert.equal(miss, null);
});

test("computeTouchFlickVelocity captures rapid swipe before liftoff", () => {
  const trail = [
    { tMs: 100, x: 150, y: 500 },
    { tMs: 120, x: 160, y: 480 },
    { tMs: 140, x: 200, y: 420 },
    { tMs: 160, x: 270, y: 330 },
  ];
  const v = computeTouchFlickVelocity(trail, 75);
  assert.ok(v.vx > 1500, `expected strong +vx, got ${v.vx}`);
  assert.ok(v.vy < -2000, `expected strong -vy, got ${v.vy}`);
  assert.ok(v.speed > 2500);

  const still = computeTouchFlickVelocity([
    { tMs: 100, x: 200, y: 200 },
    { tMs: 150, x: 200, y: 200 },
  ]);
  assert.equal(still.speed, 0);
});

test("HitVibrationController follows trauma rule, stays gentle, and obeys senses switch", () => {
  const calls = [];
  const vib = new HitVibrationController({ vibrateFn: (p) => (calls.push(p), true), minIntervalMs: 65 });

  // Blocked before user gesture
  assert.equal(vib.onHit({ magnitude: 5.0, param: 6.0, nowMs: 100 }), null);
  assert.equal(calls.length, 0);

  vib.noteUserGesture();

  // Disabled behind senses switch
  vib.setEnabled(false);
  assert.equal(vib.onHit({ magnitude: 5.0, param: 6.0, nowMs: 200 }), null);
  assert.equal(calls.length, 0);

  // Re-enabled: gentle tap vs strong slam (monotonic, short pulses)
  vib.setEnabled(true);
  const soft = vib.onHit({ magnitude: 0.4, param: 1.5, nowMs: 300 });
  assert.ok(typeof soft === "number" && soft >= 8 && soft <= 26, `soft pulse=${soft}`);

  // Cooldown suppresses contact storm within 65 ms
  assert.equal(vib.onHit({ magnitude: 4.0, param: 5.0, nowMs: 330 }), null);

  // Hard slam after cooldown adds trauma and gives stronger short double-thump
  const hard = vib.onHit({ magnitude: 10.0, param: 7.5, nowMs: 420 });
  assert.ok(Array.isArray(hard) && hard.length === 3, `hard pattern=${JSON.stringify(hard)}`);
  assert.ok(hard[0] >= soft && hard[0] <= 30, `gentle hard pulse=${JSON.stringify(hard)}`);

  // Reduced motion silences vibration completely
  vib.setFeel({ reducedMotion: true });
  assert.equal(vib.onHit({ magnitude: 10.0, param: 7.5, nowMs: 600 }), null);
});

test("Prop aim math: spawn point on camera side, ballistic throw hits aimPt under all gravities", () => {
  const roomMin = [-1.2, 0.0, -0.8];
  const roomMax = [1.2, 1.5, 0.8];
  const camPos = [0.0, 0.42, 1.32];
  const aimPt = [0.08, 0.25, 0.0];
  const dx = aimPt[0] - camPos[0];
  const dy = aimPt[1] - camPos[1];
  const dz = aimPt[2] - camPos[2];
  const dLen = Math.hypot(dx, dy, dz);
  const rayDir = [dx / dLen, dy / dLen, dz / dLen];

  const spawn = computeCameraSideSpawnPoint(camPos, rayDir, aimPt, PROP_RADII[3], roomMin, roomMax);
  assert.ok(spawn[2] > 0.35 && spawn[2] < roomMax[2] - PROP_RADII[3], `spawn=${spawn}`);
  assert.ok(spawn[0] >= roomMin[0] && spawn[0] <= roomMax[0]);
  assert.ok(spawn[1] >= roomMin[1] && spawn[1] <= roomMax[1]);

  for (const grav of [
    [0, -9.81, 0],
    [0, 9.81, 0],
    [0, 0, 0],
  ]) {
    const vel = computeTapThrowVelocity(spawn, aimPt, grav, PROP_THROW_SPEEDS[3], 8.5);
    const spd = Math.hypot(vel[0], vel[1], vel[2]);
    assert.ok(spd <= 8.5001, `speed cap violated: ${spd}`);

    const dist = Math.hypot(aimPt[0] - spawn[0], aimPt[1] - spawn[1], aimPt[2] - spawn[2]);
    const tFlight = dist / PROP_THROW_SPEEDS[3];
    const landX = spawn[0] + vel[0] * tFlight + 0.5 * grav[0] * tFlight * tFlight;
    const landY = spawn[1] + vel[1] * tFlight + 0.5 * grav[1] * tFlight * tFlight;
    const landZ = spawn[2] + vel[2] * tFlight + 0.5 * grav[2] * tFlight * tFlight;
    const err = Math.hypot(landX - aimPt[0], landY - aimPt[1], landZ - aimPt[2]);
    assert.ok(err < 0.002, `ballistic landing error ${err} m for grav=${grav}`);

    const arc = computeBallisticArc(spawn, vel, grav, roomMin, roomMax, {
      steps: 16,
      maxTime: tFlight,
      propRadius: PROP_RADII[3],
    });
    assert.ok(arc.points.length >= 2);
    const end = arc.points[arc.points.length - 1];
    assert.ok(Math.hypot(end[0] - aimPt[0], end[1] - aimPt[1], end[2] - aimPt[2]) < 0.02);
  }

  // Arc stops cleanly at room boundary when aimed hard into floor
  const floorArc = computeBallisticArc([0, 0.3, 0], [0, -5.0, 0], [0, -9.81, 0], roomMin, roomMax, {
    steps: 20,
    maxTime: 0.5,
    propRadius: 0.065,
  });
  assert.equal(floorArc.hitBoundary, true);
  assert.ok(floorArc.points[floorArc.points.length - 1][1] >= 0.065 - 1e-6);
});

test("LocalHub.setVisibility posts visibility message to worker port", () => {
  const sent = [];
  const fakePort = Object.assign(new EventTarget(), {
    postMessage(msg) {
      sent.push(msg);
    },
  });
  const hub = new LocalHub(fakePort);
  hub.setVisibility(true);
  hub.setVisibility(false);
  assert.deepEqual(sent, [
    { t: "visibility", hidden: true },
    { t: "visibility", hidden: false },
  ]);
});

test("InputController fast flick (5 and 10 world units/s) delivers >= 90% speed with senses ON + coalesced events", () => {
  // Minimal DOM & scene harness so InputController runs directly in Node
  const origWindow = globalThis.window;
  const origDoc = globalThis.document;
  const winTarget = new EventTarget();
  winTarget.innerWidth = 1000;
  winTarget.innerHeight = 1000;
  const docTarget = new EventTarget();
  docTarget.hidden = false;
  globalThis.window = winTarget;
  globalThis.document = docTarget;

  try {
    const canvas = new EventTarget();
    canvas.setPointerCapture = () => {};
    canvas.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 1000 });

    // Linear orthographic-like mapping: 500 px = 1.0 world metre on the z = 0 plane from z = 1.0 camera
    const pxPerWorld = 500;
    const scene = {
      camTarget: { x: 0, y: 0, z: 0 },
      getRayFromClientPoint(cx, cy) {
        const wx = (cx - 500) / pxPerWorld;
        const wy = (500 - cy) / pxPerWorld;
        const dx = wx;
        const dy = wy;
        const dz = -1.0;
        const len = Math.hypot(dx, dy, dz);
        return { origin: [0, 0, 1], dir: [dx / len, dy / len, dz / len], camForward: [0, 0, -1] };
      },
      intersectViewPlane(ray, planePoint, depthOffset = 0) {
        const pz = planePoint[2] + ray.camForward[2] * depthOffset;
        const t = (pz - ray.origin[2]) / ray.dir[2];
        return [ray.origin[0] + ray.dir[0] * t, ray.origin[1] + ray.dir[1] * t, pz];
      },
      projectToScreen(x, y) {
        return { x: 500 + x * pxPerWorld, y: 500 - y * pxPerWorld };
      },
      setPointerRay() {},
      updateLocalCursor() {},
      orbitBy() {},
      panBy() {},
      zoomBy() {},
    };

    const state = {
      drawnFrame: 10,
      topoEpoch: 1,
      nVerts: 0,
      interpMarkers: [{ kind: MARKER_KIND.GRAB, slot: 0, point: [0, 0, 0], target: [0.18, 0, 0] }],
      currSnap: { bodies: [{ body: 0, preset: 2, flags: 1, tear_progress: 0.4 }] },
    };

    for (const targetWorldSpeed of [5.0, 10.0]) {
      const sentInputs = [];
      const connection = {
        sendInput(inp) {
          const hit = scene.intersectViewPlane(
            { origin: inp.ray_origin, dir: inp.ray_dir, camForward: inp.cam_forward },
            [0, 0, 0],
            inp.depth_offset
          );
          sentInputs.push({ buttons: inp.buttons, worldX: hit[0], worldY: hit[1] });
        },
      };

      const ctrl = new InputController({ canvas, scene, state, connection });
      ctrl.setPseudoHapticsEnabled(true); // Senses ON (Rubber preset + extension -> strong slow resistance)

      const makeEv = (type, props) => {
        const ev = new Event(type);
        for (const [k, v] of Object.entries(props)) {
          Object.defineProperty(ev, k, { value: v, configurable: true });
        }
        return ev;
      };

      // 1. Press down at centre (x = 500 -> worldX = 0)
      let tMs = 1000;
      canvas.dispatchEvent(
        makeEv("pointerdown", {
          pointerId: 1,
          pointerType: "mouse",
          button: 0,
          clientX: 500,
          clientY: 500,
          timeStamp: tMs,
          preventDefault() {},
        })
      );

      // 2. Slow pull first (creates real virtual-cursor resistance/lag), then fast flick with 240 Hz coalesced samples
      let cx = 500;
      for (let i = 0; i < 4; i++) {
        tMs += 16;
        cx += 3; // ~187 px/s slow pull
        canvas.dispatchEvent(
          makeEv("pointermove", {
            pointerId: 1,
            pointerType: "mouse",
            clientX: cx,
            clientY: 500,
            timeStamp: tMs,
            getCoalescedEvents: () => [],
          })
        );
      }

      // 3. Fast flick at `targetWorldSpeed` m/s across 4 frames (each with 4 coalesced 240 Hz sub-samples)
      const pxPerSec = targetWorldSpeed * pxPerWorld;
      const flickStartX = cx;
      const flickStartMs = tMs;
      const beforeIdx = sentInputs.length - 1;
      const frames = 4;
      const subPerFrame = 4;
      const frameDtMs = 16;
      for (let f = 0; f < frames; f++) {
        const coalesced = [];
        for (let s = 1; s <= subPerFrame; s++) {
          const subT = tMs + (s / subPerFrame) * frameDtMs;
          const subX = cx + (pxPerSec * (frameDtMs / 1000) * s) / subPerFrame;
          coalesced.push({ clientX: subX, clientY: 500, timeStamp: subT });
        }
        tMs += frameDtMs;
        cx = coalesced[coalesced.length - 1].clientX;
        canvas.dispatchEvent(
          makeEv("pointermove", {
            pointerId: 1,
            pointerType: "mouse",
            clientX: cx,
            clientY: 500,
            timeStamp: tMs,
            getCoalescedEvents: () => coalesced,
          })
        );
      }

      const elapsedSec = (tMs - flickStartMs) / 1000;
      const realDeltaW = (cx - flickStartX) / pxPerWorld;
      const sentStartW = sentInputs[beforeIdx].worldX;
      const sentEndW = sentInputs[sentInputs.length - 1].worldX;
      const sentSpeed = (sentEndW - sentStartW) / elapsedSec;
      const realSpeed = realDeltaW / elapsedSec;
      const ratio = sentSpeed / realSpeed;

      assert.ok(
        ratio >= 0.9,
        `flick at ${targetWorldSpeed} m/s delivered ${(ratio * 100).toFixed(1)}% (${sentSpeed.toFixed(2)} / ${realSpeed.toFixed(2)} m/s)`
      );
    }

    // Also verify multi-touch rule: a second finger down/move/up NEVER breaks Finger 1's active grab
    const touchInputs = [];
    const ctrl2 = new InputController({
      canvas,
      scene,
      state,
      connection: {
        sendInput(inp) {
          touchInputs.push({ buttons: inp.buttons, dir: inp.ray_dir });
        },
      },
    });
    canvas.dispatchEvent(
      Object.assign(new Event("pointerdown"), {
        pointerId: 10,
        pointerType: "touch",
        button: 0,
        clientX: 500,
        clientY: 500,
        preventDefault() {},
      })
    );
    assert.equal(ctrl2.buttons & 1, 1, "finger 1 starts grab");
    // Second finger touches, moves, and lifts
    canvas.dispatchEvent(
      Object.assign(new Event("pointerdown"), {
        pointerId: 20,
        pointerType: "touch",
        button: 0,
        clientX: 120,
        clientY: 700,
        preventDefault() {},
      })
    );
    canvas.dispatchEvent(
      Object.assign(new Event("pointermove"), {
        pointerId: 20,
        pointerType: "touch",
        clientX: 250,
        clientY: 600,
        getCoalescedEvents: () => [],
      })
    );
    canvas.dispatchEvent(
      Object.assign(new Event("pointerup"), {
        pointerId: 20,
        pointerType: "touch",
        button: 0,
        clientX: 250,
        clientY: 600,
      })
    );
    assert.equal(ctrl2.buttons & 1, 1, "second finger must NEVER break finger 1 grab");
    assert.equal(ctrl2.activePointerId, 10);
    assert.equal(ctrl2.camDragMode, null);

    // Backgrounding releases grab cleanly (no stuck grab)
    docTarget.hidden = true;
    docTarget.dispatchEvent(new Event("visibilitychange"));
    assert.equal(ctrl2.buttons, 0, "hiding page releases grab cleanly");
    assert.equal(ctrl2.activePointerId, null);

    // Room-bounds cursor guard: narrow upright phone room [-0.65, +0.65] must never draw a 3D cursor outside the right wall
    const cursorCalls = [];
    const narrowScene = {
      ...scene,
      roomMin: [-0.65, 0.0, -0.8],
      roomMax: [0.65, 1.9, 0.8],
      intersectViewPlane() {
        // Point right of the +0.65 right wall
        return [0.92, 0.4, 0.0];
      },
      updateLocalCursor(visible, worldPos, acting) {
        cursorCalls.push({ visible, worldPos: worldPos ? worldPos.slice() : null, acting });
      },
    };
    const ctrl3 = new InputController({
      canvas,
      scene: narrowScene,
      state,
      connection: { sendInput() {} },
    });
    ctrl3.pointerInside = true;
    ctrl3.lastClientX = 900; // maps to ray.origin[0] > 0.1 -> rawHit x = +0.92 outside room
    ctrl3.lastClientY = 500;
    ctrl3.buttons = 0;
    ctrl3._updateLocalCursor();
    const hoverCall = cursorCalls[cursorCalls.length - 1];
    assert.equal(hoverCall.visible, false, "hovering right of right wall must hide 3D cursor");
    ctrl3.buttons = 1;
    ctrl3._updateLocalCursor();
    const actCall = cursorCalls[cursorCalls.length - 1];
    assert.equal(actCall.visible, true, "acting keeps 3D cursor visible");
    assert.ok(actCall.worldPos[0] <= 0.65 - 0.039, `acting cursor x (${actCall.worldPos[0]}) must stay inside right wall (0.65)`);
  } finally {
    globalThis.window = origWindow;
    globalThis.document = origDoc;
  }
});
