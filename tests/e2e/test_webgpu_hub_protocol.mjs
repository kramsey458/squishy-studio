// SPDX-License-Identifier: Apache-2.0
/**
 * Node unit tests (zero GPU required) for WebGpuProtocolSession, MovingFrame,
 * and Protocol v1 wire conformance against client/src/protocol.js & client/src/state.js.
 */

import test from "node:test";
import assert from "node:assert/strict";

import {
  BODY_FLAG,
  BTN,
  CLOSE_CODE,
  EVENT_TYPE,
  MARKER_KIND,
  MOD,
  MSG,
  PROTOCOL_VERSION,
  SNAP_FLAG,
  TOPO_FLAG,
  decodeServerMessage,
  encodeCommand,
  encodeInput,
} from "../../client/src/protocol.js";
import { ClientState } from "../../client/src/state.js";
import { MovingFrame } from "../../client/src/webgpu/frame.js";
import {
  ANCHOR_ORDER,
  ROOM_MAX,
  ROOM_MIN,
  WEBGPU_ADAPT_TIERS,
  WebGpuAdaptiveController,
  WebGpuPort,
  WebGpuProtocolSession,
} from "../../client/src/webgpu/webgpu_hub.js";

function makeMockBackend() {
  // Simple tetrahedron + 4 surface verts / 4 outward faces centred at (0, 0.25, 0)
  const rest = new Float32Array([
    -0.1, 0.15,  0.1,
     0.1, 0.15,  0.1,
     0.0, 0.35,  0.1,
     0.0, 0.25, -0.1,
  ]);
  const tris = new Uint32Array([
    0, 1, 2,
    0, 3, 1,
    1, 3, 2,
    2, 3, 0,
  ]);
  const parts = new Uint8Array([1, 1, 0, 1]);
  const anchors = ANCHOR_ORDER.map((name) => ({
    name,
    verts_morton: [0, 1, 2, 3],
    bary: [0.25, 0.25, 0.25, 0.25],
  }));

  const state = {
    pos: new Float32Array(rest),
    vel: [0, 0, 0],
    presetId: 1,
    gravity: 9.81,
    grabTarget: [0, 0, 0, 0],
    grabAnchor: [0, 0, 0, 0],
    impulses: [],
    pins: new Set(),
    resets: [],
    stepCalls: [],
  };

  const backend = {
    useF16: true,
    dt: 1 / 300,
    substepsPerFrame: 5,
    nVerts: 4,
    surfVertMorton: new Uint32Array([0, 1, 2, 3]),
    surfTrisCompact: tris,
    surfRestCompact: rest,
    surfPartCompact: parts,
    partNames: ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"],
    anchors,
    restMorton: rest,
    state,

    setMaterial(id) {
      state.presetId = id;
    },
    setGravity(gY) {
      state.gravity = gY;
    },
    setGrab(target, anchor) {
      state.grabTarget = target.slice();
      state.grabAnchor = anchor.slice();
    },
    async applyVelocityImpulse(mortonVert, dv, radius, speedCap) {
      state.impulses.push({ mortonVert, dv: dv.slice(), radius, speedCap });
    },
    async setPins(pinSet) {
      state.pins = new Set(pinSet);
    },
    async reset(height) {
      state.resets.push(height);
      state.pos = new Float32Array(rest);
      for (let i = 0; i < 4; i++) state.pos[i * 3 + 1] += height;
    },
    async step(substeps, iterations) {
      state.stepCalls.push({ substeps, iterations });
      const dtTotal = substeps * (1 / 300);
      for (let i = 0; i < 4; i++) {
        state.pos[i * 3] += state.vel[0] * dtTotal;
        state.pos[i * 3 + 1] += state.vel[1] * dtTotal;
        state.pos[i * 3 + 2] += state.vel[2] * dtTotal;
      }
      return {
        posMorton: new Float32Array(state.pos),
        gpuMs: 12.5,
        datMeta: { vtCount: 33465, eeCount: 83780, totalRefreshes: 12, overflowEvents: 0 },
      };
    },
  };
  return backend;
}

test("MovingFrame schedule, choose, and advance match physics/frame.py rules", () => {
  const f = MovingFrame.forConfig({ dt: 1 / 300, queryRadius: 0.02, datGamma: 0.85, bodyRadius: 0.002 });
  assert.equal(f.period, 5);
  assert.ok(Math.abs(f.speedCap - 14.4) < 1e-6);

  // step(5) and 5x step(1) choose at identical substep indices (0, 5, 10...)
  assert.deepEqual(f.schedule(0, 5), [{ choose: true, substeps: 5 }]);
  const oneByOne = [];
  for (let k = 0; k < 5; k++) oneByOne.push(...f.schedule(k, 1));
  assert.deepEqual(
    oneByOne.map((p) => p.choose),
    [true, false, false, false, false]
  );
  assert.equal(f.schedule(5, 1)[0].choose, true);

  // choose threshold & cap
  assert.deepEqual(f.choose([0.05, 0, 0]), [0, 0, 0]);
  assert.deepEqual(f.choose([NaN, 0, 0]), [0, 0, 0]);
  const capped = f.choose([30, 0, 0]);
  assert.ok(Math.abs(capped[0] - 14.4) < 1e-6);

  // advance without damping
  f.velocity = [0, -3.0, 0];
  const offs = f.advance(5);
  assert.equal(offs.length, 6);
  assert.ok(Math.abs(offs[5][1] - (-3.0 * (5 / 300))) < 1e-9);
});

test("connect sequence emits HELLO -> STATUS -> SCENE -> TOPOLOGY -> VERTEX_ATTR per §1.6", () => {
  const backend = makeMockBackend();
  const sess = new WebGpuProtocolSession(backend);

  // Loading state connect
  const loadingFrames = sess.buildConnectBurst(false).map((b) => decodeServerMessage(b));
  assert.deepEqual(loadingFrames.map((m) => m.type), [MSG.HELLO, MSG.STATUS]);
  assert.equal(loadingFrames[1].payload.phase, "loading");

  // Ready connect burst
  const readyFrames = sess.buildConnectBurst(true).map((b) => decodeServerMessage(b));
  assert.deepEqual(
    readyFrames.map((m) => m.type),
    [MSG.HELLO, MSG.STATUS, MSG.SCENE, MSG.TOPOLOGY, MSG.VERTEX_ATTR]
  );

  const hello = readyFrames[0].payload;
  assert.equal(hello.protocol, PROTOCOL_VERSION);
  assert.equal(hello.game, "Squishy Studio");
  assert.equal(hello.tick_hz, 60);
  assert.ok(Math.abs(hello.dt - 1 / 300) < 1e-9);
  assert.equal(hello.substeps_per_frame, 5);
  assert.deepEqual(hello.room.min, Array.from(ROOM_MIN));
  assert.deepEqual(hello.room.max, Array.from(ROOM_MAX));
  assert.equal(hello.position_encoding, "f32");
  assert.equal(hello.default_preset, 1);
  assert.equal(hello.presets.length, 4);
  assert.deepEqual(hello.presets[1], { id: 1, name: "Gummy" });
  assert.equal(hello.anchors.length, 10);
  assert.equal(hello.test_commands, false);
  assert.ok(hello.tools.some((t) => t.id === 0 && t.name === "grab"));
  assert.ok(hello.tools.some((t) => t.id === 1 && t.name === "poke"));

  const status = readyFrames[1].payload;
  assert.equal(status.phase, "ready");
  assert.equal(status.progress, 1.0);

  const scene = readyFrames[2].payload;
  assert.equal(scene.settings.preset, 1);
  assert.equal(scene.settings.gravity_mode, "normal");
  assert.equal(scene.bodies.length, 1);
  assert.equal(scene.bodies[0].kind, "buddy");
  assert.equal(scene.parts.length, 7);

  const topo = readyFrames[3];
  assert.equal(topo.topo_epoch, 1);
  assert.equal(topo.n_verts, 4);
  assert.equal(topo.n_tris, 4);
  assert.equal(topo.flags & TOPO_FLAG.RESYNC, TOPO_FLAG.RESYNC);

  const vattr = readyFrames[4];
  assert.equal(vattr.topo_epoch, 1);
  assert.equal(vattr.n_verts, 4);
  assert.equal(vattr.attrs.length, 16);
});

test("COMMAND parsing at byte 8 with seq + REPLY in seq order + presets, gravity, time_scale, reset, debug, resync", async () => {
  let clock = 10.0;
  const backend = makeMockBackend();
  const sess = new WebGpuProtocolSession(backend, { nowSec: () => (clock += 0.3) });

  // Send multiple commands encoded via client/src/protocol.js:encodeCommand
  const cmds = [
    encodeCommand(1, { cmd: "set_preset", preset: 2 }),
    encodeCommand(2, { cmd: "set_preset", preset: 99 }), // out of range
    encodeCommand(3, { cmd: "set_gravity", mode: "flip" }),
    encodeCommand(4, { cmd: "set_time_scale", value: 0.4 }),
    encodeCommand(5, { cmd: "set_debug", on: true }),
    encodeCommand(6, { cmd: "test_pause", on: true }), // test_off
    encodeCommand(7, { cmd: "nonexistent_cmd" }), // unknown
  ];
  for (const buf of cmds) {
    assert.equal(sess.enqueueRaw(buf).closeCode, null);
  }

  const out = (await sess.tick()).map((b) => decodeServerMessage(b));
  const replies = out.filter((m) => m.type === MSG.REPLY).map((m) => m.payload);
  assert.equal(replies.length, 7);
  assert.deepEqual(replies.map((r) => r.seq), [1, 2, 3, 4, 5, 6, 7]);
  assert.equal(replies[0].ok, true);
  assert.equal(replies[1].ok, false);
  assert.equal(replies[1].error, "range");
  assert.equal(replies[2].ok, true);
  assert.equal(replies[3].ok, true);
  assert.equal(replies[4].ok, true);
  assert.equal(replies[5].ok, false);
  assert.equal(replies[5].error, "test_off");
  assert.equal(replies[6].ok, false);
  assert.equal(replies[6].error, "unknown");

  assert.equal(backend.state.presetId, 2);
  assert.equal(backend.state.gravity, -9.81);

  // SCENE + STATS + SNAPSHOT emitted
  const sceneMsg = out.find((m) => m.type === MSG.SCENE);
  assert.ok(sceneMsg);
  assert.equal(sceneMsg.payload.settings.preset, 2);
  assert.equal(sceneMsg.payload.settings.gravity_mode, "flip");
  assert.equal(sceneMsg.payload.settings.time_scale, 0.4);

  const statsMsg = out.find((m) => m.type === MSG.STATS);
  assert.ok(statsMsg);
  assert.equal(statsMsg.payload.contact_pairs, 33465 + 83780);
  assert.equal(statsMsg.payload.dat_refreshes, 12);
  assert.equal(statsMsg.payload.overflows, 0);

  const snap = out.find((m) => m.type === MSG.SNAPSHOT);
  assert.ok(snap);
  assert.equal(snap.frame, 1);
  assert.equal(snap.last_input_seq, 7);
  assert.equal(snap.substeps, 2); // 0.4 * 5 = 2 substeps!
  assert.ok(Math.abs(snap.gravity[0]) < 1e-6);
  assert.ok(Math.abs(snap.gravity[1] - 9.81) < 1e-5);
  assert.ok(Math.abs(snap.gravity[2]) < 1e-6);
  assert.equal(snap.bodies[0].preset, 2);
  assert.equal(snap.anchors.length, 30);
  assert.ok((snap.flags & SNAP_FLAG.DISCONTINUITY) !== 0); // first snapshot

  // Reset sets discontinuity cleanly inside tick and never decreases frame
  assert.equal(sess.enqueueRaw(encodeCommand(8, { cmd: "reset", height: 0.5 })).closeCode, null);
  const out2 = (await sess.tick()).map((b) => decodeServerMessage(b));
  const snap2 = out2.find((m) => m.type === MSG.SNAPSHOT);
  assert.equal(snap2.frame, 2);
  assert.equal(snap2.last_input_seq, 8);
  assert.ok((snap2.flags & SNAP_FLAG.DISCONTINUITY) !== 0);
  assert.deepEqual(backend.state.resets, [0.5]);

  // Resync emits SCENE + TOPOLOGY + VERTEX_ATTR + REPLY
  assert.equal(sess.enqueueRaw(encodeCommand(9, { cmd: "resync" })).closeCode, null);
  const out3 = (await sess.tick()).map((b) => decodeServerMessage(b));
  assert.ok(out3.some((m) => m.type === MSG.TOPOLOGY && (m.flags & TOPO_FLAG.RESYNC) !== 0));
  assert.ok(out3.some((m) => m.type === MSG.VERTEX_ATTR));
  assert.ok(out3.some((m) => m.type === MSG.REPLY && m.payload.seq === 9 && m.payload.ok));
});

test("INPUT grab, drag, throw, shift-anchor, cancel, poke, and pin work end-to-end", async () => {
  let clock = 1.0;
  const backend = makeMockBackend();
  const sess = new WebGpuProtocolSession(backend, { nowSec: () => (clock += 0.016) });
  await sess.tick(); // frame 1

  // 1. Grab press via ray pick hitting front triangle (z = 0.1, x = 0, y = 0.22)
  const press = encodeInput({
    seq: 10,
    client_ms: 100,
    ray_origin: [0, 0.22, 1.0],
    ray_dir: [0, 0, -1],
    cam_forward: [0, 0, -1],
    depth_offset: 0,
    buttons: BTN.ACT,
    modifiers: 0,
    tool: 0,
    view_frame: 1,
  });
  assert.equal(sess.enqueueRaw(press).closeCode, null);
  let out = (await sess.tick()).map((b) => decodeServerMessage(b));
  let snap = out.find((m) => m.type === MSG.SNAPSHOT);
  assert.equal(snap.last_input_seq, 10);
  assert.equal(snap.substeps, 5);
  assert.equal(snap.bodies[0].state, 7); // STATE_HELD
  assert.ok((snap.bodies[0].flags & BODY_FLAG.GRABBED) !== 0);
  assert.equal(snap.markers.length, 1);
  assert.equal(snap.markers[0].kind, MARKER_KIND.GRAB);
  assert.ok(backend.state.grabTarget[3] > 0); // stiffness active!

  // 2. Drag right quickly over 2 ticks -> builds target velocity
  for (let step = 1; step <= 2; step++) {
    const drag = encodeInput({
      seq: 10 + step,
      client_ms: 100 + step * 16,
      ray_origin: [0.3 * step, 0.22, 1.0],
      ray_dir: [0, 0, -1],
      cam_forward: [0, 0, -1],
      depth_offset: 0,
      buttons: BTN.ACT,
      modifiers: 0,
      tool: 0,
      view_frame: snap.frame,
    });
    sess.enqueueRaw(drag);
    out = (await sess.tick()).map((b) => decodeServerMessage(b));
    snap = out.find((m) => m.type === MSG.SNAPSHOT);
  }
  assert.ok(backend.state.grabTarget[0] > 0.5);

  // 3. Release -> clears grab spring and applies capped throw impulse
  const release = encodeInput({
    seq: 13,
    client_ms: 150,
    ray_origin: [0.6, 0.22, 1.0],
    ray_dir: [0, 0, -1],
    cam_forward: [0, 0, -1],
    depth_offset: 0,
    buttons: 0,
    modifiers: 0,
    tool: 0,
    view_frame: snap.frame,
  });
  sess.enqueueRaw(release);
  out = (await sess.tick()).map((b) => decodeServerMessage(b));
  snap = out.find((m) => m.type === MSG.SNAPSHOT);
  assert.equal(backend.state.grabTarget[3], 0);
  assert.equal(snap.markers.length, 0);
  assert.equal(backend.state.impulses.length, 1);
  assert.ok(backend.state.impulses[0].dv[0] > 1.0);
  assert.ok(Math.hypot(...backend.state.impulses[0].dv) <= 10.0 + 1e-5);

  // 4. Poke (tool = 1) applies impulse along ray_dir
  const poke = encodeInput({
    seq: 14,
    client_ms: 170,
    ray_origin: [0, 0.22, 1.0],
    ray_dir: [0, 0, -1],
    cam_forward: [0, 0, -1],
    depth_offset: 0,
    buttons: BTN.ACT,
    modifiers: 0,
    tool: 1,
    view_frame: snap.frame,
  });
  sess.enqueueRaw(poke);
  await sess.tick();
  assert.equal(backend.state.impulses.length, 2);
  assert.ok(backend.state.impulses[1].dv[2] < -4.0);

  // Release button before next tool press
  sess.enqueueRaw(encodeInput({
    seq: 15, client_ms: 180, ray_origin: [0, 0.22, 1], ray_dir: [0, 0, -1],
    cam_forward: [0, 0, -1], depth_offset: 0, buttons: 0, modifiers: 0, tool: 2, view_frame: snap.frame,
  }));
  await sess.tick();

  // 5. Pin toggle (tool = 2) on and off
  const pinOn = encodeInput({
    seq: 16, client_ms: 190, ray_origin: [0, 0.22, 1], ray_dir: [0, 0, -1],
    cam_forward: [0, 0, -1], depth_offset: 0, buttons: BTN.ACT, modifiers: 0, tool: 2,
    view_frame: snap.frame, pick_vertex: 2, pick_epoch: 1,
  });
  sess.enqueueRaw(pinOn);
  out = (await sess.tick()).map((b) => decodeServerMessage(b));
  snap = out.find((m) => m.type === MSG.SNAPSHOT);
  assert.equal(backend.state.pins.size, 1);
  assert.equal(snap.markers.length, 1);
  assert.equal(snap.markers[0].kind, MARKER_KIND.PIN);

  // Shift+Release anchor from grab
  sess.enqueueRaw(encodeInput({
    seq: 17, client_ms: 200, ray_origin: [0, 0.22, 1], ray_dir: [0, 0, -1],
    cam_forward: [0, 0, -1], depth_offset: 0, buttons: 0, modifiers: 0, tool: 0, view_frame: snap.frame,
  }));
  sess.enqueueRaw(encodeInput({
    seq: 18, client_ms: 205, ray_origin: [0, 0.22, 1], ray_dir: [0, 0, -1],
    cam_forward: [0, 0, -1], depth_offset: 0, buttons: BTN.ACT, modifiers: MOD.SHIFT, tool: 0,
    view_frame: snap.frame, pick_vertex: 0, pick_epoch: 1,
  }));
  sess.enqueueRaw(encodeInput({
    seq: 19, client_ms: 210, ray_origin: [0, 0.22, 1], ray_dir: [0, 0, -1],
    cam_forward: [0, 0, -1], depth_offset: 0, buttons: 0, modifiers: MOD.SHIFT, tool: 0, view_frame: snap.frame,
  }));
  out = (await sess.tick()).map((b) => decodeServerMessage(b));
  snap = out.find((m) => m.type === MSG.SNAPSHOT);
  assert.equal(backend.state.pins.size, 2);
  assert.ok(snap.markers.some((m) => m.kind === MARKER_KIND.ANCHOR));
});

test("ClientState ingests full WebGpuProtocolSession stream with zero errors and emits impact events", async () => {
  const backend = makeMockBackend();
  const sess = new WebGpuProtocolSession(backend);
  const clientState = new ClientState();

  for (const buf of sess.buildConnectBurst(true)) {
    const msg = decodeServerMessage(buf);
    if (msg.type === MSG.HELLO) clientState.applyHello(msg.payload);
    else if (msg.type === MSG.TOPOLOGY) clientState.applyTopology(msg);
    else if (msg.type === MSG.VERTEX_ATTR) clientState.applyVertexAttr(msg);
    else if (msg.type === MSG.SCENE) clientState.scene = msg.payload;
    else if (msg.type === MSG.STATUS) clientState.status = msg.payload;
  }
  assert.equal(clientState.nVerts, 4);
  assert.equal(clientState.nTris, 4);

  // Simulate falling fast toward floor then stopping suddenly at floor -> impact event!
  backend.state.vel = [0, -4.0, 0];
  let frames = await sess.tick(); // frame 1 (discontinuity)
  for (const b of frames) {
    const m = decodeServerMessage(b);
    if (m.type === MSG.SNAPSHOT) clientState.applySnapshot(m, 100);
  }
  frames = await sess.tick(); // frame 2: moving down at -4 m/s
  for (const b of frames) {
    const m = decodeServerMessage(b);
    if (m.type === MSG.SNAPSHOT) clientState.applySnapshot(m, 116);
  }
  // Place lowest vertex on floor and stop velocity -> sudden upward dv
  for (let i = 0; i < 4; i++) backend.state.pos[i * 3 + 1] = i === 0 ? 0.001 : 0.15;
  backend.state.vel = [0, 0.0, 0];
  frames = await sess.tick(); // frame 3: impact!
  const snap3 = frames.map((b) => decodeServerMessage(b)).find((m) => m.type === MSG.SNAPSHOT);
  clientState.applySnapshot(snap3, 132);
  assert.equal(clientState.snapshotsReceived, 3);
  assert.ok(snap3.events.some((e) => e.type === EVENT_TYPE.IMPACT));
});

test("wire validation enforces version 4002, malformed 4004, and non-finite input drop", () => {
  const backend = makeMockBackend();
  const sess = new WebGpuProtocolSession(backend);

  // Wrong version -> 4002
  assert.equal(sess.enqueueRaw(new Uint8Array([2, MSG.COMMAND, 0, 0, 1, 0, 0, 0, 123, 125])).closeCode, CLOSE_CODE.VERSION);
  // Truncated INPUT (< 72 bytes) -> 4004
  assert.equal(sess.enqueueRaw(new Uint8Array([1, MSG.INPUT, 0, 0, 1, 0, 0, 0])).closeCode, CLOSE_CODE.LIMIT_OR_MALFORMED);
  // Invalid JSON in COMMAND -> 4004
  assert.equal(sess.enqueueRaw(new Uint8Array([1, MSG.COMMAND, 0, 0, 1, 0, 0, 0, 123])).closeCode, CLOSE_CODE.LIMIT_OR_MALFORMED);
  // Short ray_dir (< 0.5) -> dropped cleanly (null closeCode, not queued)
  const badRay = encodeInput({
    seq: 99, client_ms: 0, ray_origin: [0, 0, 0], ray_dir: [0, 0, 0.1],
    cam_forward: [0, 0, -1], depth_offset: 0, buttons: 1, modifiers: 0, tool: 0, view_frame: 0,
  });
  assert.equal(sess.enqueueRaw(badRay).closeCode, null);
  assert.equal(sess._queued.length, 0);
});

test("WEBGPU_ADAPT_TIERS uses direct dispatch only, degrades gracefully without kick-out, and recovers up", () => {
  assert.ok(WEBGPU_ADAPT_TIERS.length >= 6);
  let prevScale = 1.0;
  for (const tier of WEBGPU_ADAPT_TIERS) {
    assert.equal(tier.minIters, 0, `${tier.name} must avoid D3D12 indirect adaptive-K`);
    assert.ok(Math.abs(tier.dt - 1 / 300) < 1e-9);
    assert.ok(tier.renderScale <= prevScale + 1e-9);
    prevScale = tier.renderScale;
  }
  const lastTier = WEBGPU_ADAPT_TIERS[WEBGPU_ADAPT_TIERS.length - 1];
  assert.equal(lastTier.autoSlowMo, true);
  assert.ok(lastTier.renderScale < 0.7);

  // Cold-boot warmup ignores mild startup jitter
  const ctrl = new WebGpuAdaptiveController({ warmupTicks: 10 });
  for (let i = 0; i < 10; i++) {
    assert.equal(ctrl.observeTick(24.0, 12.0).changed, false);
  }
  assert.equal(ctrl.tierIndex, 0);

  // Sustained load steps down cleanly through iterations -> renderScale -> autoSlowMo
  for (let i = 0; i < 60; i++) {
    ctrl.observeTick(42.0, 35.0);
  }
  assert.equal(ctrl.tierIndex, WEBGPU_ADAPT_TIERS.length - 1);
  assert.equal(ctrl.inAutoSlowMo, true);
  assert.ok(ctrl.renderScale < 0.7);

  // Perf windows NEVER kick out even at low real-time ratio
  for (let w = 0; w < 10; w++) {
    const kick = ctrl.observePerfWindow({ elapsedSec: 1.0, realtimeRatio: 0.35, ticksPerSec: 12.0 });
    assert.equal(kick, false);
  }
  assert.equal(ctrl.tooSlowTriggered, false);

  // Removing load climbs back up even with occasional single-tick jitter
  for (let i = 0; i < 600; i++) {
    const jitter = (i % 25 === 0) ? 29.0 : 8.5;
    ctrl.observeTick(jitter, 6.0);
  }
  assert.ok(ctrl.tierIndex <= 2, `expected recovery to 60Hz tier, got T${ctrl.tierIndex}`);
  assert.equal(ctrl.inAutoSlowMo, false);
});

test("WebGpuPort device-loss handler auto-recovers and falls back to one-click manual restart", async () => {
  // Construct a lightweight instance without running _boot() (no real GPU needed in Node)
  const port = Object.create(WebGpuPort.prototype);
  const events = [];
  port._emit = (data) => events.push(data);
  port._running = true;
  port._recovering = false;
  port._deviceLostWaitingUser = false;
  port.deviceLossCount = 0;
  port.adapterName = "Mock GPU";
  port.liveGen = 1;
  port.booted = true;
  port.pageHidden = false;
  let loopStarted = 0;
  port._startLoop = () => { loopStarted += 1; };

  // 1) First loss: auto-recovery fails -> emits plain can_restart=true prompt
  let attempt = 0;
  port._recreateDeviceAndRestore = async () => {
    attempt += 1;
    if (attempt === 1) throw new Error("GPU driver still resetting");
    port.solver = { useF16: true };
    return { restoredState: true, tier: WEBGPU_ADAPT_TIERS[1] };
  };

  await port._handleDeviceLost({ reason: "unknown", message: "DXGI_ERROR_DEVICE_RESET" });
  assert.equal(port.deviceLossCount, 1);
  assert.equal(port._deviceLostWaitingUser, true);
  assert.equal(loopStarted, 0);
  const promptEvt = events[events.length - 1];
  assert.equal(promptEvt.t, "device_lost");
  assert.equal(promptEvt.recovering, false);
  assert.equal(promptEvt.can_restart, true);

  // 2) User clicks Restart -> _restartFromUser succeeds and resumes loop
  await port._restartFromUser();
  assert.equal(port._deviceLostWaitingUser, false);
  assert.equal(loopStarted, 1);
  const recEvt = events[events.length - 1];
  assert.equal(recEvt.t, "device_recovered");
  assert.equal(recEvt.restored_state, true);
  assert.equal(recEvt.adapt_tier, 1);
});
