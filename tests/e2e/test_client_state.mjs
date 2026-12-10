import test from "node:test";
import assert from "node:assert/strict";

import { SurfaceBuffers, isBodyPartAllParked } from "../../client/src/normals.js";
import { ClientState } from "../../client/src/state.js";
import { PROP_FLAG, SNAP_FLAG, TOPO_FLAG } from "../../client/src/protocol.js";

test("SurfaceBuffers averages welded positions and keeps sharp rims between skin and interior", () => {
  // Two triangles meeting at a 90-degree edge:
  // tri 0 (skin, mat=0) lies in XY plane (normal +Z)
  // tri 1 (interior, mat=1) lies in XZ plane (normal +Y)
  // tri 2 (hidden, mat=2) must be ignored
  // vertex 4 is welded to vertex 0
  const sb = new SurfaceBuffers(16, 16);
  const tri = new Uint32Array([
    0, 1, 2, // skin: (0,0,0), (1,0,0), (0,1,0) -> +Z
    0, 3, 1, // interior: (0,0,0), (0,0,1), (1,0,0) -> +Y
    4, 2, 3, // hidden -> ignored
  ]);
  const triMat = new Uint8Array([0, 1, 2]);
  sb.rebuildIndices(tri, triMat, 3);

  assert.equal(sb.skinIndexCount, 3);
  assert.equal(sb.interiorIndexCount, 3);

  const pos = new Float32Array([
    0.0, 0.0, 0.0, // v0
    1.0, 0.0, 0.0, // v1
    0.0, 1.0, 0.0, // v2
    0.0, 0.0, 1.0, // v3
    0.02, 0.0, 0.0, // v4 welded to v0 -> avg x = 0.01
  ]);
  const weld = new Uint32Array([0, 1, 2, 3, 0]);
  sb.updatePositionsAndNormals(pos, weld, 5);

  // Welded position average for v0 and v4
  assert.ok(Math.abs(sb.weldedPos[0] - 0.01) < 1e-6);
  assert.ok(Math.abs(sb.weldedPos[12] - 0.01) < 1e-6);

  // Skin normal at v0 is +Z; interior normal at v0 is +Y (sharp rim preserved!)
  assert.ok(sb.skinNormals[2] > 0.99);
  assert.ok(Math.abs(sb.skinNormals[1]) < 1e-5);
  assert.ok(sb.interiorNormals[1] > 0.99);
  assert.ok(Math.abs(sb.interiorNormals[2]) < 1e-5);
  // v4 shares v0's skin normal
  assert.ok(sb.skinNormals[14] > 0.99);
  // v0 and v1 sit on the skin/interior rim (vertMatMask === 3)
  assert.equal(sb.vertMatMask[0], 3);
  assert.equal(sb.vertMatMask[1], 3);
  assert.equal(sb.vertMatMask[2], 1);
  assert.equal(sb.vertMatMask[3], 2);

  // Welded VERTEX_ATTR averaging: v0 has frost=200, v4 (welded to v0) has frost=100 -> avg 150/255
  const vattr = new Uint8Array(5 * 4);
  vattr[0] = 200;
  vattr[4 * 4] = 100;
  sb.updateWeldedVertexAttrs(vattr, weld, 5);
  assert.ok(Math.abs(sb.weldedVAttr[0] - 150 / 255) < 1e-5);
  assert.ok(Math.abs(sb.weldedVAttr[16] - 150 / 255) < 1e-5);
});

test("isBodyPartAllParked distinguishes active torn-off head from parked head", () => {
  const body = new Uint8Array([0, 0, 0, 0, 1, 1]);
  const part = new Uint8Array([0, 0, 1, 1, 0, 1]); // part 0 = head
  // Body 0 head detached into active piece 2 -> NOT parked
  const pieceActive = new Uint16Array([2, 2, 0, 0, 10, 10]);
  assert.equal(isBodyPartAllParked(body, part, pieceActive, 6, 0, 0), false);
  // Body 0 head parked (0xFFFF) -> parked, body 1 head still active
  const pieceParked = new Uint16Array([0xffff, 0xffff, 0, 0, 10, 10]);
  assert.equal(isBodyPartAllParked(body, part, pieceParked, 6, 0, 0), true);
  assert.equal(isBodyPartAllParked(body, part, pieceParked, 6, 1, 0), false);
});

test("ClientState handles candidate-B seam break (n_new_verts=0) and sliver parking via TOPO_DIFF", () => {
  const st = new ClientState();
  st.applyHello({ limits: { max_verts: 16, max_tris: 16, max_bodies: 1 }, anchors: ["head_centre"] });
  // 4 verts: v3 welded to v0; tri 0 skin, tri 1 buried seam (mat=2)
  st.applyTopology({
    flags: 0,
    topo_epoch: 1,
    n_verts: 4,
    n_tris: 2,
    n_bodies: 1,
    tri: new Uint32Array([0, 1, 2, 3, 2, 1]),
    rest_pos: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0]),
    weld: new Uint32Array([0, 1, 2, 0]),
    piece: new Uint16Array([0, 0, 0, 0]),
    body: new Uint8Array([0, 0, 0, 0]),
    part: new Uint8Array([0, 0, 0, 3]),
    tri_material: new Uint8Array([0, 2]),
  });

  // Seam break: n_new_verts=0, reveal tri 1 as interior (mat=1), unweld v3 into piece 1
  st.applyTopoDiff({
    from_epoch: 1,
    to_epoch: 2,
    n_new_verts: 0,
    n_tri_set: 1,
    n_vert_set: 1,
    tear_id: 7,
    rest_pos: new Float32Array(0),
    weld: new Uint32Array(0),
    parent: new Uint32Array(0),
    tri_set: new Uint32Array([1, 3, 2, 1, 1]),
    vert_set: new Uint32Array([3, 3, 1, 0 | (3 << 8)]),
  });
  assert.equal(st.topoEpoch, 2);
  assert.equal(st.nVerts, 4);
  assert.equal(st.weld[3], 3);
  assert.equal(st.piece[3], 1);
  assert.equal(st.triMaterial[1], 1);

  // Sliver parking: v3 -> piece 0xFFFF, tri 1 -> (0,0,0) hidden (mat=2)
  st.applyTopoDiff({
    from_epoch: 2,
    to_epoch: 3,
    n_new_verts: 0,
    n_tri_set: 1,
    n_vert_set: 1,
    tear_id: 0,
    rest_pos: new Float32Array(0),
    weld: new Uint32Array(0),
    parent: new Uint32Array(0),
    tri_set: new Uint32Array([1, 0, 0, 0, 2]),
    vert_set: new Uint32Array([3, 3, 0xffff, 0 | (3 << 8)]),
  });
  assert.equal(st.piece[3], 0xffff);
  assert.equal(st.triMaterial[1], 2);
});

test("ClientState handles epoch mismatch resync-once, undrawn events, TOPO_DIFF parent interp, discontinuity, and latency probe", () => {
  const st = new ClientState();
  let resyncCount = 0;
  const seenEvents = [];
  st.onRequestResync = () => resyncCount++;
  st.onEvent = (ev) => seenEvents.push(ev);

  st.applyHello({
    limits: { max_verts: 32, max_tris: 32, max_bodies: 2 },
    anchors: ["head_centre"],
  });

  // Initial TOPOLOGY epoch 1, 3 verts, 1 tri
  st.applyTopology({
    flags: 0,
    topo_epoch: 1,
    n_verts: 3,
    n_tris: 1,
    n_bodies: 1,
    tri: new Uint32Array([0, 1, 2]),
    rest_pos: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]),
    weld: new Uint32Array([0, 1, 2]),
    piece: new Uint16Array([0, 0, 0]),
    body: new Uint8Array([0, 0, 0]),
    part: new Uint8Array([0, 0, 0]),
    tri_material: new Uint8Array([0]),
  });

  // Send input seq=1 at t=100ms
  st.recordInputSent(1, 100);

  // Snapshot for epoch 1 arrives at t=112ms
  st.applySnapshot(
    {
      flags: 0,
      frame: 10,
      topo_epoch: 1,
      last_input_seq: 1,
      sim_time: 0.16,
      server_time: 10.0,
      time_scale: 1.0,
      frame_ms: 4.0,
      gravity: [0, -9.81, 0],
      n_verts: 3,
      substeps: 5,
      bodies: [],
      pos: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]),
      anchors: new Float32Array([0, 0.3, 0]),
      props: [],
      markers: [],
      events: [],
    },
    112
  );

  // First rAF at t=120ms draws snapshot -> resolves latency probe (total=20ms, network=12ms)
  const f1 = st.sampleFrame(120);
  assert.equal(f1.frame, 10);
  assert.equal(st.latencySamples.length, 1);
  assert.equal(st.latencySamples[0].totalMs, 20);
  assert.equal(st.latencySamples[0].networkMs, 12);

  // Snapshot with wrong epoch 99: events MUST still be processed, resync sent ONCE, positions NOT drawn
  st.applySnapshot(
    {
      flags: 0,
      frame: 11,
      topo_epoch: 99,
      last_input_seq: 1,
      sim_time: 0.18,
      server_time: 10.016,
      time_scale: 1.0,
      frame_ms: 4.0,
      gravity: [0, -9.81, 0],
      n_verts: 3,
      substeps: 5,
      bodies: [],
      pos: new Float32Array([9, 9, 9, 9, 9, 9, 9, 9, 9]),
      anchors: new Float32Array([0, 0.3, 0]),
      props: [],
      markers: [],
      events: [{ type: 2, body: 0, a: 1, b: 2 }],
    },
    130
  );
  // Second mismatched snapshot should NOT resend resync
  st.applySnapshot(
    {
      flags: 0,
      frame: 12,
      topo_epoch: 99,
      last_input_seq: 1,
      sim_time: 0.2,
      server_time: 10.032,
      time_scale: 1.0,
      frame_ms: 4.0,
      gravity: [0, -9.81, 0],
      n_verts: 3,
      substeps: 5,
      bodies: [],
      pos: new Float32Array([9, 9, 9, 9, 9, 9, 9, 9, 9]),
      anchors: new Float32Array([0, 0.3, 0]),
      props: [],
      markers: [],
      events: [],
    },
    140
  );
  assert.equal(resyncCount, 1);
  assert.equal(seenEvents.length, 1);
  assert.equal(st.currSnap.frame, 10);

  // TOPO_DIFF from epoch 1 -> 2 adding vertex 3 with parent=1 and interior tri
  st.applyTopoDiff({
    from_epoch: 1,
    to_epoch: 2,
    n_new_verts: 1,
    n_tri_set: 1,
    n_vert_set: 1,
    tear_id: 5,
    rest_pos: new Float32Array([1, 0, 0]),
    weld: new Uint32Array([3]),
    parent: new Uint32Array([1]),
    tri_set: new Uint32Array([1, 0, 3, 2, 1]),
    vert_set: new Uint32Array([3, 3, 2, 0 | (3 << 8)]),
  });
  assert.equal(st.topoEpoch, 2);
  assert.equal(st.nVerts, 4);
  assert.equal(st.nTris, 2);
  assert.equal(st.triMaterial[1], 1);
  // New vertex 3 inherited parent 1's previous position (1, 0, 0)
  assert.equal(st.currSnap.pos[9], 1);

  // Snapshot epoch 2 moves vertex 3 to (2, 0, 0); at half-span alpha = 0.5 -> x = 1.5
  st.applySnapshot(
    {
      flags: 0,
      frame: 13,
      topo_epoch: 2,
      last_input_seq: 1,
      sim_time: 0.22,
      server_time: 10.02,
      time_scale: 1.0,
      frame_ms: 4.0,
      gravity: [0, -9.81, 0],
      n_verts: 4,
      substeps: 5,
      bodies: [],
      pos: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 2, 0, 0]),
      anchors: new Float32Array([0, 0.3, 0]),
      props: [{ prop: 1, kind: 0, flags: PROP_FLAG.NEW, pos: [0.5, 0.5, 0], quat: [0, 0, 0, 1] }],
      markers: [],
      events: [],
    },
    150
  );
  const f2 = st.sampleFrame(160); // elapsed 10ms / span 20ms = 0.5
  assert.ok(Math.abs(f2.pos[9] - 1.5) < 1e-5);

  // Discontinuity snapshot jumps immediately with zero interpolation
  st.applySnapshot(
    {
      flags: SNAP_FLAG.DISCONTINUITY,
      frame: 14,
      topo_epoch: 2,
      last_input_seq: 1,
      sim_time: 0.24,
      server_time: 10.04,
      time_scale: 1.0,
      frame_ms: 4.0,
      gravity: [0, -9.81, 0],
      n_verts: 4,
      substeps: 5,
      bodies: [],
      pos: new Float32Array([0, 0, 0, 5, 0, 0, 0, 1, 0, 6, 0, 0]),
      anchors: new Float32Array([0, 0.3, 0]),
      props: [],
      markers: [],
      events: [],
    },
    170
  );
  const f3 = st.sampleFrame(171);
  assert.equal(f3.alpha, 1.0);
  assert.equal(f3.pos[3], 5);
  assert.equal(f3.pos[9], 6);

  // Snapshot with an IMPACT event (type 1) snaps alpha=1.0 immediately so contact pose lands in sync with VFX
  st.applySnapshot(
    {
      flags: 0,
      frame: 15,
      topo_epoch: 2,
      last_input_seq: 1,
      sim_time: 0.26,
      server_time: 10.06,
      time_scale: 1.0,
      frame_ms: 4.0,
      gravity: [0, -9.81, 0],
      n_verts: 4,
      substeps: 5,
      bodies: [],
      pos: new Float32Array([0, 0, 0, 5, 0, 0, 0, 0.4, 0, 6, 0, 0]),
      anchors: new Float32Array([0, 0.15, 0]),
      props: [],
      markers: [],
      events: [{ type: 1, body: 0, magnitude: 8.5, param: 6.2, pos: [0, 0, 0], vec: [0, 1, 0] }],
    },
    190
  );
  const f4 = st.sampleFrame(191);
  assert.equal(f4.alpha, 1.0, "impact snapshot must render at exact contact pose without pre-impact air-gap");
  assert.ok(Math.abs(f4.pos[7] - 0.4) < 1e-5);
  assert.ok(Math.abs(f4.anchors[1] - 0.15) < 1e-5);

  // A light contact (Boop lies or rolls on the floor: an event in most ticks) blends like any
  // snapshot, so the body moves in each frame of a screen faster than 60 Hz
  st.applySnapshot(
    {
      flags: 0,
      frame: 16,
      topo_epoch: 2,
      last_input_seq: 1,
      sim_time: 0.2767,
      server_time: 10.0767,
      time_scale: 1.0,
      frame_ms: 4.0,
      gravity: [0, -9.81, 0],
      n_verts: 4,
      substeps: 5,
      bodies: [],
      pos: new Float32Array([0, 0, 0, 5, 0, 0, 0, 0.5, 0, 6, 0, 0]),
      anchors: new Float32Array([0, 0.15, 0]),
      props: [],
      markers: [],
      events: [{ type: 1, body: 0, magnitude: 0.3, param: 0.2, pos: [0, 0, 0], vec: [0, 1, 0] }],
    },
    207
  );
  const f5 = st.sampleFrame(212);
  assert.ok(f5.alpha > 0.2 && f5.alpha < 0.4, `a light contact must blend between ticks (alpha ${f5.alpha})`);
  assert.ok(Math.abs(f5.pos[7] - (0.4 + 0.1 * f5.alpha)) < 1e-5);

  // A strong contact that lasts for some ticks (a landing slide, the hit on a door): only its first
  // snapshot shows at once. The snapshots after it blend, so the pose does not hold in each tick.
  const strongSnap = (frame, serverTime, y) => ({
    flags: 0,
    frame,
    topo_epoch: 2,
    last_input_seq: 1,
    sim_time: serverTime - 9.8,
    server_time: serverTime,
    time_scale: 1.0,
    frame_ms: 4.0,
    gravity: [0, -9.81, 0],
    n_verts: 4,
    substeps: 5,
    bodies: [],
    pos: new Float32Array([0, 0, 0, 5, 0, 0, 0, y, 0, 6, 0, 0]),
    anchors: new Float32Array([0, 0.15, 0]),
    props: [],
    markers: [],
    events: [{ type: 1, body: 0, magnitude: 8.5, param: 6.2, pos: [0, 0, 0], vec: [0, 1, 0] }],
  });
  st.applySnapshot(strongSnap(17, 10.0933, 0.6), 224);
  const f6 = st.sampleFrame(225);
  assert.equal(f6.alpha, 1.0, "the first snapshot of a strong contact shows at once");
  assert.ok(Math.abs(f6.pos[7] - 0.6) < 1e-5);
  st.applySnapshot(strongSnap(18, 10.11, 0.7), 241);
  const f7 = st.sampleFrame(246);
  assert.ok(f7.alpha > 0.2 && f7.alpha < 0.4, `the next snapshot of the same strong contact must blend (alpha ${f7.alpha})`);
  assert.ok(Math.abs(f7.pos[7] - (0.6 + 0.1 * f7.alpha)) < 1e-5);
  // A snapshot with no strong contact ends it: the next strong contact shows at once again
  st.applySnapshot({ ...strongSnap(19, 10.1267, 0.8), events: [] }, 258);
  st.applySnapshot(strongSnap(20, 10.1433, 0.9), 275);
  const f8 = st.sampleFrame(276);
  assert.equal(f8.alpha, 1.0, "a new strong contact shows at once");
  assert.ok(Math.abs(f8.pos[7] - 0.9) < 1e-5);
});
