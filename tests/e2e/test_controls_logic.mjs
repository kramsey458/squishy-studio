// Pure unit + InputController tests for zero-confusion controls, Hand tap/drag/slap,
// Smart Nail place/yank/remove, first-play guide, and two-finger camera pinch/pan separation.
import test from "node:test";
import assert from "node:assert/strict";

import {
  CONTROL_META,
  FirstPlayGuideController,
  GUIDE_STEPS,
  GUIDE_STORAGE_KEY,
  MAX_HINT_LENGTH,
  SLINGSHOT_SPEEDS,
  SLINGSHOT_PULL_MAX_PX,
  SLINGSHOT_OVER_PX,
  slingshotPxScale,
  computeSlingshotLaunch,
  createTwoFingerSession,
  decidePointerDownMode,
  decidePointerUpOutcome,
  decideSecondFingerAction,
  findNearestNailMarker,
  getLockedToolHint,
  getToolHint,
  getToolLabel,
  isEmptyDoubleTap,
  isQuickTap,
  isToolMergedOutOfPalette,
  stepTwoFingerSession,
  traceBallisticHitOnBoop,
  chargeRingStyle,
} from "../../client/src/controls_logic.js";
import { InputController } from "../../client/src/input.js";
import { MARKER_KIND } from "../../client/src/protocol.js";

test("Every tool has a plain label, icon, and <=60 char hint with no 'click' on coarse pointer", () => {
  const entries = Object.values(CONTROL_META);
  assert.ok(entries.length >= 19, `expected all 19 protocol tools, got ${entries.length}`);

  for (const meta of entries) {
    const label = getToolLabel(meta.id);
    assert.ok(label.length >= 2 && label.length <= 16, `${meta.name} label=${label}`);
    assert.notEqual(label, "Flip G", "cryptic label Flip G must be replaced");
    assert.notEqual(label, "Pulse", "cryptic label Pulse must be replaced");
    assert.ok(meta.icon && meta.icon.length > 0, `missing icon for ${meta.name}`);

    const coarseHint = getToolHint(meta.id, { coarse: true, isOn: false });
    const fineHint = getToolHint(meta.id, { coarse: false, isOn: false });
    assert.ok(coarseHint.length > 0 && coarseHint.length <= MAX_HINT_LENGTH, `${meta.name} coarse: ${coarseHint}`);
    assert.ok(fineHint.length > 0 && fineHint.length <= MAX_HINT_LENGTH, `${meta.name} fine: ${fineHint}`);
    assert.ok(!/\bclick/i.test(coarseHint), `coarse hint for ${meta.name} must not contain 'click': ${coarseHint}`);

    if (meta.kind === "command") {
      const onCoarse = getToolHint(meta.id, { coarse: true, isOn: true });
      const onFine = getToolHint(meta.id, { coarse: false, isOn: true });
      assert.ok(onCoarse.length > 0 && onCoarse.length <= MAX_HINT_LENGTH, `${meta.name} onCoarse: ${onCoarse}`);
      assert.ok(onFine.length > 0 && onFine.length <= MAX_HINT_LENGTH, `${meta.name} onFine: ${onFine}`);
      assert.ok(!/\bclick/i.test(onCoarse), `coarse ON hint for ${meta.name} must not contain 'click': ${onCoarse}`);
    }

    const lockedHint = getLockedToolHint(meta.id, { price: 90, currency: "$", affordable: false, coarse: true });
    assert.ok(lockedHint.length > 0 && lockedHint.length <= MAX_HINT_LENGTH, `lockedHint=${lockedHint}`);
    assert.ok(lockedHint.includes("$90"), `locked hint must include price: ${lockedHint}`);
    assert.ok(!/\bclick/i.test(lockedHint), `coarse locked hint must not contain 'click': ${lockedHint}`);
  }
});

test("Slap (tool 1) is visible in palette with plain label and distinct hint from Hand", () => {
  assert.equal(isToolMergedOutOfPalette("poke", 0), false);
  assert.equal(isToolMergedOutOfPalette("poke", 2), false);
  assert.equal(isToolMergedOutOfPalette("poke", 1), false);
  assert.equal(getToolLabel("poke"), "Slap");
  assert.notEqual(getToolHint("poke", { coarse: true }), getToolHint("grab", { coarse: true }));
  assert.equal(isToolMergedOutOfPalette("grab", 0), false);
  assert.equal(isToolMergedOutOfPalette("pin", 0), false);
});

test("Hand and Nail gesture classifiers separate tap, drag, place, yank, and nail remove", () => {
  // Hand: tap -> poke, drag -> release_grab, tap on nail -> remove_nail
  assert.equal(
    decidePointerDownMode({ activeTool: 0, pickedBody: true, nearNail: false, hasActiveNail: false }),
    "grab_or_tap_poke"
  );
  assert.equal(
    decidePointerUpOutcome({ downMode: "grab_or_tap_poke", durationMs: 90, maxMovePx: 3 }),
    "poke"
  );
  assert.equal(
    decidePointerUpOutcome({ downMode: "grab_or_tap_poke", durationMs: 240, maxMovePx: 4 }),
    "release_grab"
  );
  assert.equal(
    decidePointerUpOutcome({ downMode: "grab_or_tap_poke", durationMs: 90, maxMovePx: 14 }),
    "release_grab"
  );
  assert.equal(
    decidePointerUpOutcome({ downMode: "grab_or_tap_poke", durationMs: 60, maxMovePx: 2, isCancel: true }),
    "release_grab"
  );
  assert.equal(
    decidePointerDownMode({ activeTool: 0, pickedBody: true, nearNail: true, hasActiveNail: true }),
    "pending_nail_remove"
  );
  assert.equal(
    decidePointerUpOutcome({ downMode: "pending_nail_remove", durationMs: 75, maxMovePx: 3 }),
    "remove_nail"
  );

  // Nail: on body -> drag_nail (lifts/drags limb anywhere & pins on release); on nail -> remove_nail
  assert.equal(
    decidePointerDownMode({ activeTool: 2, pickedBody: true, nearNail: false, hasActiveNail: false }),
    "drag_nail"
  );
  assert.equal(
    decidePointerDownMode({ activeTool: 2, pickedBody: true, nearNail: false, hasActiveNail: true }),
    "drag_nail"
  );
  assert.equal(
    decidePointerDownMode({ activeTool: 2, pickedBody: true, nearNail: true, hasActiveNail: true }),
    "pending_nail_remove"
  );
  assert.equal(
    decidePointerUpOutcome({ downMode: "pending_nail_remove", durationMs: 60, maxMovePx: 3 }),
    "remove_nail"
  );
  assert.equal(
    decidePointerUpOutcome({ downMode: "pending_nail_remove", durationMs: 220, maxMovePx: 45 }),
    "release_grab"
  );

  assert.equal(isQuickTap({ durationMs: 180, maxMovePx: 9.9 }), true);
  assert.equal(isQuickTap({ durationMs: 181, maxMovePx: 2 }), false);
  assert.equal(isQuickTap({ durationMs: 80, maxMovePx: 10 }), false);
});

test("findNearestNailMarker selects closest PIN marker within radius and ignores other markers", () => {
  const markers = [
    { kind: MARKER_KIND.GRAB, slot: 0, point: [0, 0, 0], target: [200, 300, 0] },
    { kind: MARKER_KIND.PIN, slot: 1, point: [0, 0, 0], target: [220, 300, 0] },
    { kind: MARKER_KIND.PIN, slot: 2, point: [0, 0, 0], target: [280, 300, 0] },
  ];
  const hit = findNearestNailMarker({
    clientX: 205,
    clientY: 300,
    radiusPx: 44,
    markers,
    projectFn: (x, y) => ({ x, y }),
  });
  assert.ok(hit);
  assert.equal(hit.marker.slot, 1);
  assert.equal(hit.distPx, 15);

  const miss = findNearestNailMarker({
    clientX: 100,
    clientY: 100,
    radiusPx: 44,
    markers,
    projectFn: (x, y) => ({ x, y }),
  });
  assert.equal(miss, null);
});

test("FirstPlayGuideController runs 3 steps on player actions, persists done, and handles broken storage", () => {
  assert.equal(GUIDE_STEPS.length, 3);
  const store = new Map();
  const storage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };

  const g1 = new FirstPlayGuideController({ storage, coarse: true });
  assert.equal(g1.getState().visible, true);
  assert.equal(g1.getState().stepId, "drag");
  // Out-of-order action does not advance
  assert.equal(g1.recordAction("poke"), false);
  assert.equal(g1.recordAction("drag"), true);
  assert.equal(g1.getState().stepId, "flick");
  assert.equal(g1.recordAction("flick"), true);
  assert.equal(g1.getState().stepId, "poke");
  assert.ok(!/\bclick/i.test(g1.getState().text));
  assert.equal(g1.recordAction("poke"), true);
  assert.equal(g1.getState().visible, false);
  assert.equal(g1.getState().done, true);
  assert.equal(store.get(GUIDE_STORAGE_KEY), "done");

  // Second visit: never shows again
  const g2 = new FirstPlayGuideController({ storage, coarse: true });
  assert.equal(g2.getState().visible, false);
  assert.equal(g2.getState().done, true);

  // Broken storage never throws
  const broken = {
    getItem() {
      throw new Error("denied");
    },
    setItem() {
      throw new Error("denied");
    },
  };
  const g3 = new FirstPlayGuideController({ storage: broken, coarse: false });
  assert.equal(g3.getState().visible, true);
  assert.equal(g3.skip(), true);
  assert.equal(g3.getState().visible, false);
});

test("Two-finger camera session strictly separates pinch-zoom from two-finger pan (including sequential pointermove)", () => {
  // Pure pinch: fingers spread apart by 120 px (with sequential per-finger moves) -> ONLY zoom!
  const pinch = createTwoFingerSession(150, 400, 250, 400, 1000);
  let totalDist = 0;
  let totalPan = 0;
  for (let i = 1; i <= 6; i++) {
    const x1 = 150 - i * 10;
    const x2Prev = 250 + (i - 1) * 10;
    const x2 = 250 + i * 10;
    for (const [ax, bx] of [
      [x1, x2Prev],
      [x1, x2],
    ]) {
      const res = stepTwoFingerSession(pinch, ax, 400, bx, 400, { touchOrbit: false, nowMs: 1000 + i * 16 });
      if (res.action === "zoom") totalDist += res.dDist;
      if (res.action === "pan" || res.action === "orbit") totalPan += Math.hypot(res.dx, res.dy);
      assert.notEqual(res.action, "orbit");
      assert.notEqual(res.action, "pan");
    }
  }
  assert.equal(pinch.lockedMode, "pinch");
  assert.equal(totalDist, 120);
  assert.equal(totalPan, 0);

  // Pure two-finger drag with realistic browser SEQUENTIAL pointermove(f1) then pointermove(f2)
  // even at slow 65 ms frame gaps -> MUST lock to "pan" (never false "pinch")!
  const drag = createTwoFingerSession(130, 400, 200, 400, 1000);
  let dragPanX = 0;
  let dragZoom = 0;
  for (let i = 1; i <= 6; i++) {
    const x1 = 130 + i * 20;
    const x2Prev = 200 + (i - 1) * 20;
    const x2 = 200 + i * 20;
    // Finger 1 arrives BEFORE Finger 2 in the same tick (even after a 65 ms IPC delay!)
    for (const [ax, bx] of [
      [x1, x2Prev],
      [x1, x2],
    ]) {
      const res = stepTwoFingerSession(drag, ax, 400, bx, 400, { touchOrbit: false, nowMs: 1000 + i * 65 });
      if (res.action === "pan") dragPanX += res.dx;
      if (res.action === "zoom") dragZoom += Math.abs(res.dDist);
      assert.notEqual(res.action, "orbit");
      assert.notEqual(res.action, "zoom");
    }
  }
  assert.equal(drag.lockedMode, "pan");
  assert.equal(dragPanX, 120);
  assert.equal(dragZoom, 0);

  // Orbit ONLY fires when explicitly enabled in settings
  const orbitDrag = createTwoFingerSession(130, 400, 200, 400, 1000);
  const resOrb = stepTwoFingerSession(orbitDrag, 160, 400, 230, 400, { touchOrbit: true, nowMs: 1020 });
  assert.equal(resOrb.action, "orbit");

  // Simultaneous second finger on Boop starts camera; held grab (>100ms) keeps grab!
  assert.equal(
    decideSecondFingerAction({ isHolding: true, firstFingerAgeMs: 20, firstFingerMovePx: 1 }),
    "start_camera"
  );
  assert.equal(
    decideSecondFingerAction({ isHolding: true, firstFingerAgeMs: 220, firstFingerMovePx: 0 }),
    "keep_grab"
  );
  assert.equal(
    decideSecondFingerAction({ isHolding: true, firstFingerAgeMs: 60, firstFingerMovePx: 25 }),
    "keep_grab"
  );

  // Double-tap empty space
  assert.equal(isEmptyDoubleTap({ nowMs: 1200, x: 50, y: 120, prevTap: { tMs: 1000, x: 60, y: 125 } }), true);
  assert.equal(isEmptyDoubleTap({ nowMs: 1500, x: 50, y: 120, prevTap: { tMs: 1000, x: 50, y: 120 } }), false);
  assert.equal(isEmptyDoubleTap({ nowMs: 1150, x: 150, y: 120, prevTap: { tMs: 1000, x: 50, y: 120 } }), false);
});

test("InputController touch: Hand tap pokes cleanly, simultaneous pinch zooms without orbit/grab, double-tap fits", () => {
  const origWindow = globalThis.window;
  const origDoc = globalThis.document;
  const winTarget = new EventTarget();
  winTarget.innerWidth = 390;
  winTarget.innerHeight = 844;
  const docTarget = new EventTarget();
  docTarget.hidden = false;
  globalThis.window = winTarget;
  globalThis.document = docTarget;

  try {
    const canvas = new EventTarget();
    canvas.setPointerCapture = () => {};
    canvas.getBoundingClientRect = () => ({ left: 0, top: 0, width: 390, height: 844 });

    let zoomCalls = 0;
    let panCalls = 0;
    let orbitCalls = 0;
    let fitCalls = 0;

    const scene = {
      camTarget: { x: 0, y: 0.3, z: 0 },
      surfaceBuffers: { weldedPos: new Float32Array([0, 0.3, 0]) },
      getRayFromClientPoint(cx, cy) {
        return { origin: [0, 0.3, 1.5], dir: [(cx - 195) * 0.001, (422 - cy) * 0.001, -1], camForward: [0, 0, -1] };
      },
      intersectViewPlane() {
        return [0, 0.3, 0];
      },
      projectToScreen(x, y) {
        return { x: 195 + x * 200, y: 422 - (y - 0.3) * 200, z: 0.2 };
      },
      setPointerRay() {},
      updateLocalCursor() {},
      orbitBy() {
        orbitCalls++;
      },
      panBy() {
        panCalls++;
      },
      zoomBy() {
        zoomCalls++;
      },
      setCameraPreset(name) {
        if (name === "default") fitCalls++;
      },
    };

    const state = {
      drawnFrame: 5,
      topoEpoch: 1,
      nVerts: 1,
      piece: new Uint16Array([0]),
      interpMarkers: [],
      currSnap: { bodies: [{ body: 0, preset: 1, flags: 0, tear_progress: 0 }] },
    };

    const sent = [];
    const guideActions = [];
    const ctrl = new InputController({
      canvas,
      scene,
      state,
      connection: { sendInput: (inp) => sent.push({ tool: inp.tool, buttons: inp.buttons, pv: inp.pick_vertex }) },
      onGuideAction: (a) => guideActions.push(a),
    });

    const mk = (type, props) => {
      const ev = new Event(type);
      for (const [k, v] of Object.entries(props)) Object.defineProperty(ev, k, { value: v, configurable: true });
      return ev;
    };

    // 1. Hand tap on Boop -> releases grab cleanly and fires tool=1 poke pulse!
    canvas.dispatchEvent(mk("pointerdown", { pointerId: 1, pointerType: "touch", clientX: 195, clientY: 422, preventDefault() {} }));
    canvas.dispatchEvent(mk("pointerup", { pointerId: 1, pointerType: "touch", clientX: 197, clientY: 423 }));
    assert.equal(ctrl.buttons, 0, "tap must never leave grab stuck");
    assert.ok(sent.some((s) => s.tool === 1 && s.buttons === 1 && s.pv === 0), "tap on Hand must fire poke");
    assert.equal(sent[sent.length - 1].buttons, 0, "final input after tap must have buttons=0");
    assert.deepEqual(guideActions, ["poke"]);

    // 2. Simultaneous pinch with finger 1 on Boop and finger 2 on floor -> zooms, NO grab, NO orbit!
    sent.length = 0;
    canvas.dispatchEvent(mk("pointerdown", { pointerId: 2, pointerType: "touch", clientX: 195, clientY: 422, preventDefault() {} }));
    canvas.dispatchEvent(mk("pointerdown", { pointerId: 3, pointerType: "touch", clientX: 195, clientY: 540, preventDefault() {} }));
    assert.equal(ctrl.buttons, 0, "simultaneous pinch cancels tentative grab");
    canvas.dispatchEvent(mk("pointermove", { pointerId: 2, pointerType: "touch", clientX: 195, clientY: 362, getCoalescedEvents: () => [] }));
    canvas.dispatchEvent(mk("pointermove", { pointerId: 3, pointerType: "touch", clientX: 195, clientY: 600, getCoalescedEvents: () => [] }));
    canvas.dispatchEvent(mk("pointerup", { pointerId: 2, pointerType: "touch", clientX: 195, clientY: 362 }));
    canvas.dispatchEvent(mk("pointerup", { pointerId: 3, pointerType: "touch", clientX: 195, clientY: 600 }));
    assert.ok(zoomCalls >= 1, "pinch must zoom");
    assert.equal(orbitCalls, 0, "pinch must NEVER orbit");
    assert.equal(panCalls, 0, "pinch must NEVER pan");

    // 3. Double-tap on empty space -> calls setCameraPreset("default")
    canvas.dispatchEvent(mk("pointerdown", { pointerId: 4, pointerType: "touch", clientX: 40, clientY: 160, preventDefault() {} }));
    canvas.dispatchEvent(mk("pointerup", { pointerId: 4, pointerType: "touch", clientX: 40, clientY: 160 }));
    canvas.dispatchEvent(mk("pointerdown", { pointerId: 5, pointerType: "touch", clientX: 42, clientY: 162, preventDefault() {} }));
    canvas.dispatchEvent(mk("pointerup", { pointerId: 5, pointerType: "touch", clientX: 42, clientY: 162 }));
    assert.equal(fitCalls, 1, "double-tap on empty space must fit view");

    // 4. Prop tool (Bowling Ball = 5) slingshot throw on touch -> shows live preview, sends throw_prop on release!
    for (const propName of ["ball", "crate", "bowling_ball"]) {
      const h = getToolHint(propName, { coarse: true });
      assert.ok(/pull back/i.test(h), `${propName} hint must explain pull back: ${h}`);
      assert.ok(h.length <= 60, `${propName} hint must be <=60 chars: ${h}`);
    }
    const sentCmds = [];
    ctrl.connection.sendCommand = (cmd) => sentCmds.push(cmd);
    scene.getCameraBasis = () => ({ right: [1, 0, 0], up: [0, 1, 0] });
    scene.roomMin = [-1.2, 0.0, -0.8];
    scene.roomMax = [1.2, 1.5, 0.8];
    scene.setThrowPreview = () => {};

    ctrl.setTool(5);
    let touchDefaultPrevented = false;
    canvas.dispatchEvent(mk("touchstart", { touches: [{ clientX: 195, clientY: 422 }], cancelable: true, preventDefault() { touchDefaultPrevented = true; } }));
    assert.equal(touchDefaultPrevented, true, "touchstart on canvas must prevent long-press callout");

    // Pull back on Boop -> front slingshot throws at high speed (a full pull, scaled to the phone screen)
    const fullPullPx = Math.round(SLINGSHOT_PULL_MAX_PX * slingshotPxScale(390, 844));
    canvas.dispatchEvent(mk("pointerdown", { pointerId: 6, pointerType: "touch", clientX: 195, clientY: 422, preventDefault() {} }));
    canvas.dispatchEvent(mk("pointermove", { pointerId: 6, pointerType: "touch", clientX: 195, clientY: 422 + fullPullPx, getCoalescedEvents: () => [] }));
    const slFull = ctrl.getSlingshotState();
    assert.equal(slFull.active, true);
    assert.equal(slFull.mode, "front_slingshot");
    assert.ok(slFull.speed >= 31.5 && slFull.speed <= 32.1, `expected ~32 m/s full pull, got ${slFull.speed}`);
    canvas.dispatchEvent(mk("pointerup", { pointerId: 6, pointerType: "touch", clientX: 195, clientY: 422 + fullPullPx }));
    assert.equal(ctrl.getSlingshotState().active, false);
    assert.equal(sentCmds.length, 1);
    assert.equal(sentCmds[0].cmd, "throw_prop");
    assert.equal(sentCmds[0].kind, 2);

    // Pull out then drag back to start -> cancels with 0 throw!
    sentCmds.length = 0;
    canvas.dispatchEvent(mk("pointerdown", { pointerId: 7, pointerType: "touch", clientX: 80, clientY: 360, preventDefault() {} }));
    canvas.dispatchEvent(mk("pointermove", { pointerId: 7, pointerType: "touch", clientX: 20, clientY: 360, getCoalescedEvents: () => [] }));
    assert.equal(ctrl.getSlingshotState().mode, "side_slingshot");
    canvas.dispatchEvent(mk("pointermove", { pointerId: 7, pointerType: "touch", clientX: 82, clientY: 361, getCoalescedEvents: () => [] }));
    assert.equal(ctrl.getSlingshotState().cancelled, true, "dragging back to start must cancel");
    canvas.dispatchEvent(mk("pointerup", { pointerId: 7, pointerType: "touch", clientX: 82, clientY: 361 }));
    assert.equal(sentCmds.length, 0, "cancelled slingshot must not throw");
  } finally {
    globalThis.window = origWindow;
    globalThis.document = origDoc;
  }
});

test("computeSlingshotLaunch & traceBallisticHitOnBoop: tap, side/above/front speeds and hit detection", () => {
  const base = {
    toolId: 5,
    pressX: 100,
    pressY: 300,
    startWorld: [-0.6, 0.35, 0.0],
    camSideStart: [0.0, 0.35, 0.55],
    aimWorld: [0.0, 0.30, 0.0],
    camRight: [1, 0, 0],
    camUp: [0, 1, 0],
    gravity: [0, -9.81, 0],
    roomMin: [-1.2, 0.0, -0.8],
    roomMax: [1.2, 1.5, 0.8],
    propRadius: 0.095,
  };
  // Side pull left -> launches RIGHT (+X) with increasing speed
  const low = computeSlingshotLaunch({ ...base, pressedOnBoop: false, curX: 70, curY: 300, maxPullPx: 30 });
  const mid = computeSlingshotLaunch({ ...base, pressedOnBoop: false, curX: 15, curY: 300, maxPullPx: 85 });
  const full = computeSlingshotLaunch({ ...base, pressedOnBoop: false, curX: 100 - SLINGSHOT_PULL_MAX_PX, curY: 300, maxPullPx: SLINGSHOT_PULL_MAX_PX });
  assert.ok(low.vel[0] > 0 && mid.vel[0] > low.vel[0] && full.vel[0] > mid.vel[0]);
  assert.ok(Math.abs(full.speed - SLINGSHOT_SPEEDS[5][1]) < 0.05);

  // Pull up -> launches DOWN (-Y)
  const above = computeSlingshotLaunch({ ...base, pressedOnBoop: false, startWorld: [0, 1.1, 0], curX: 100, curY: 200, maxPullPx: 100 });
  assert.ok(above.vel[1] < -10, `pulling up must throw down, got vy=${above.vel[1]}`);

  // Ballistic trace detects Boop vertex along path
  const surfPos = new Float32Array([0.0, 0.32, 0.0]);
  const tr = traceBallisticHitOnBoop({
    startPos: [-0.6, 0.35, 0.0],
    vel: [18.0, 0.8, 0.0],
    gravity: [0, -9.81, 0],
    roomMin: base.roomMin,
    roomMax: base.roomMax,
    propRadius: 0.095,
    surfPos,
    nVerts: 1,
  });
  assert.equal(tr.hitBoop, true, "ballistic trace must detect hit on Boop");
});

test("chargeRingStyle: the ring follows the server's charge and never invents one", () => {
  const zero = chargeRingStyle(0, 5.8);
  assert.equal(zero.sweep, 0);
  assert.equal(zero.full, false);
  assert.equal(zero.label, "6 m/s");
  const half = chargeRingStyle(0.5, 18.9);
  assert.ok(Math.abs(half.sweep - Math.PI) < 1e-9);
  assert.equal(half.label, "19 m/s");
  const full = chargeRingStyle(1, 32);
  assert.ok(Math.abs(full.sweep - Math.PI * 2) < 1e-9);
  assert.equal(full.full, true);
  assert.ok(full.width > half.width);
  assert.equal(full.label, "32 m/s");
  // Out-of-range and missing values stay inside the ring.
  assert.equal(chargeRingStyle(7, 32).sweep, Math.PI * 2);
  assert.equal(chargeRingStyle(-1, 32).sweep, 0);
  assert.equal(chargeRingStyle(NaN, NaN).sweep, 0);
  assert.equal(chargeRingStyle(0.3, 0).label, "");
  assert.equal(MARKER_KIND.CHARGE, 6);
});


test("slingshot pulls are set for a desktop mouse: sane at 200 px, the safety limit at a long drag", () => {
  assert.equal(slingshotPxScale(1280, 720), 1);
  assert.equal(slingshotPxScale(1920, 1080), 1);
  assert.ok(Math.abs(slingshotPxScale(390, 844) - 390 / 720) < 1e-9, "a phone screen scales the pulls down");
  assert.equal(slingshotPxScale(100, 100), 0.4);
  assert.equal(slingshotPxScale(NaN, 720), 1);
  const base = {
    toolId: 5, pressX: 700, pressY: 360, curY: 360,
    startWorld: [-0.6, 0.35, 0.0], camSideStart: [0.0, 0.35, 0.55], aimWorld: [0.0, 0.30, 0.0],
    camRight: [1, 0, 0], camUp: [0, 1, 0], gravity: [0, -9.81, 0],
    roomMin: [-1.2, 0.0, -0.8], roomMax: [1.2, 1.5, 0.8], propRadius: 0.095, pressedOnBoop: false,
  };
  const at = (px) => computeSlingshotLaunch({ ...base, curX: 700 - px, maxPullPx: px });
  assert.ok(Math.abs(at(SLINGSHOT_PULL_MAX_PX).speed - 32) < 0.5, "the full pull gives the sane speed");
  const safetyPx = SLINGSHOT_PULL_MAX_PX + SLINGSHOT_OVER_PX * Math.log(400 / 32);
  assert.ok(safetyPx > 450 && safetyPx < 600, `the safety limit needs a long drag, got ${safetyPx} px`);
  assert.ok(at(Math.ceil(safetyPx) + 5).speed > 395, "a long drag reaches the safety limit");
  assert.ok(at(700).speed <= 400.5, "never past the safety limit");
  let prev = 0;
  for (let px = 20; px <= 650; px += 10) {
    const s = at(px).speed;
    assert.ok(s >= prev - 0.6, `speed must grow with the pull (${px} px: ${s} < ${prev})`);
    prev = s;
  }
});
