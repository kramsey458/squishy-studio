import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import {
  MSG,
  VersionMismatchError,
  decodeServerMessage,
  encodeCommand,
  encodeInput,
} from "../../client/src/protocol.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES_DIR = path.join(__dirname, "fixtures");
const manifest = JSON.parse(fs.readFileSync(path.join(FIXTURES_DIR, "manifest.json"), "utf8"));

function readFixture(name) {
  const buf = fs.readFileSync(path.join(FIXTURES_DIR, manifest[name].file));
  // Copy into a cleanly aligned ArrayBuffer
  const ab = new ArrayBuffer(buf.byteLength);
  new Uint8Array(ab).set(buf);
  return ab;
}

function assertFloatArrayClose(actual, expected, tol = 1e-5) {
  assert.equal(actual.length, expected.length, "array length mismatch");
  for (let i = 0; i < expected.length; i++) {
    assert.ok(
      Math.abs(actual[i] - expected[i]) <= tol,
      `index ${i}: actual=${actual[i]} expected=${expected[i]} tol=${tol}`
    );
  }
}

test("decodes all JSON server fixtures (HELLO, SCENE, STATUS, STATS, REPLY, METRICS)", () => {
  for (const name of ["hello", "scene", "status", "stats", "reply", "metrics"]) {
    const exp = manifest[name];
    const dec = decodeServerMessage(readFixture(name));
    assert.equal(dec.type, exp.type);
    assert.equal(dec.flags, exp.flags);
    assert.deepEqual(dec.payload, exp.payload);
  }
});

test("decodes TOPOLOGY fixture with odd counts, padding, and extension section", () => {
  const exp = manifest.topology;
  const dec = decodeServerMessage(readFixture("topology"));
  assert.equal(dec.type, MSG.TOPOLOGY);
  assert.equal(dec.flags, exp.flags);
  assert.equal(dec.topo_epoch, exp.topo_epoch);
  assert.equal(dec.n_verts, exp.n_verts);
  assert.equal(dec.n_tris, exp.n_tris);
  assert.equal(dec.n_bodies, exp.n_bodies);
  assert.deepEqual(Array.from(dec.tri), exp.tri);
  assertFloatArrayClose(dec.rest_pos, exp.rest_pos, 1e-6);
  assert.deepEqual(Array.from(dec.weld), exp.weld);
  assert.deepEqual(Array.from(dec.piece), exp.piece);
  assert.deepEqual(Array.from(dec.body), exp.body);
  assert.deepEqual(Array.from(dec.part), exp.part);
  assert.deepEqual(Array.from(dec.tri_material), exp.tri_material);
  assert.equal(dec.extensions.length, 1);
  assert.equal(dec.extensions[0].id, 0x0101);
});

test("decodes TOPO_DIFF fixture with extension section", () => {
  const exp = manifest.topo_diff;
  const dec = decodeServerMessage(readFixture("topo_diff"));
  assert.equal(dec.type, MSG.TOPO_DIFF);
  assert.equal(dec.from_epoch, exp.from_epoch);
  assert.equal(dec.to_epoch, exp.to_epoch);
  assert.equal(dec.tear_id, exp.tear_id);
  assert.equal(dec.n_new_verts, exp.n_new_verts);
  assert.equal(dec.n_tri_set, exp.n_tri_set);
  assert.equal(dec.n_vert_set, exp.n_vert_set);
  assertFloatArrayClose(dec.rest_pos, exp.rest_pos, 1e-6);
  assert.deepEqual(Array.from(dec.weld), exp.weld);
  assert.deepEqual(Array.from(dec.parent), exp.parent);
  assert.deepEqual(Array.from(dec.tri_set), exp.tri_set);
  assert.deepEqual(Array.from(dec.vert_set), exp.vert_set);
  assert.equal(dec.extensions.length, 1);
});

function checkSnapshot(dec, exp, posTol) {
  assert.equal(dec.type, MSG.SNAPSHOT);
  assert.equal(dec.flags, exp.flags);
  assert.equal(dec.quantized, exp.quantized);
  assert.equal(dec.frame, exp.frame);
  assert.equal(dec.topo_epoch, exp.topo_epoch);
  assert.equal(dec.last_input_seq, exp.last_input_seq);
  assert.ok(Math.abs(dec.sim_time - exp.sim_time) < 1e-9);
  assert.ok(Math.abs(dec.server_time - exp.server_time) < 1e-9);
  assert.ok(Math.abs(dec.time_scale - exp.time_scale) < 1e-6);
  assert.ok(Math.abs(dec.frame_ms - exp.frame_ms) < 1e-5);
  assertFloatArrayClose(dec.gravity, exp.gravity, 1e-5);
  assert.equal(dec.n_verts, exp.n_verts);
  assert.equal(dec.substeps, exp.substeps);

  assert.equal(dec.bodies.length, exp.bodies.length);
  for (let i = 0; i < exp.bodies.length; i++) {
    const a = dec.bodies[i];
    const b = exp.bodies[i];
    assert.equal(a.body, b.body);
    assert.equal(a.state, b.state);
    assert.equal(a.preset, b.preset);
    assert.equal(a.flags, b.flags);
    assert.ok(Math.abs(a.tear_progress - b.tear_progress) < 1e-5);
    assert.ok(Math.abs(a.core_speed - b.core_speed) < 1e-5);
    assert.equal(a.n_pieces, b.n_pieces);
    assert.equal(a.core_piece, b.core_piece);
  }

  assertFloatArrayClose(dec.pos, exp.pos, posTol);
  assertFloatArrayClose(dec.anchors, exp.anchors, 1e-5);

  assert.equal(dec.props.length, exp.props.length);
  for (let i = 0; i < exp.props.length; i++) {
    const a = dec.props[i];
    const b = exp.props[i];
    assert.equal(a.prop, b.prop);
    assert.equal(a.kind, b.kind);
    assert.equal(a.flags, b.flags);
    assertFloatArrayClose(a.pos, b.pos, 1e-5);
    assertFloatArrayClose(a.quat, b.quat, 1e-5);
  }

  assert.equal(dec.markers.length, exp.markers.length);
  for (let i = 0; i < exp.markers.length; i++) {
    const a = dec.markers[i];
    const b = exp.markers[i];
    assert.equal(a.slot, b.slot);
    assert.equal(a.kind, b.kind);
    assertFloatArrayClose(a.point, b.point, 1e-5);
    assertFloatArrayClose(a.target, b.target, 1e-5);
  }

  assert.equal(dec.events.length, exp.events.length);
  for (let i = 0; i < exp.events.length; i++) {
    const a = dec.events[i];
    const b = exp.events[i];
    assert.equal(a.type, b.type);
    assert.equal(a.body, b.body);
    assert.equal(a.a, b.a);
    assert.equal(a.b, b.b);
    assertFloatArrayClose(a.pos, b.pos, 1e-5);
    assertFloatArrayClose(a.vec, b.vec, 1e-5);
    assert.ok(Math.abs(a.magnitude - b.magnitude) < 1e-5);
    assert.ok(Math.abs(a.param - b.param) < 1e-5);
  }
}

test("decodes SNAPSHOT f32 fixture with extensions", () => {
  const exp = manifest.snapshot_f32;
  const dec = decodeServerMessage(readFixture("snapshot_f32"));
  checkSnapshot(dec, exp, 1e-6);
  assert.equal(dec.extensions.length, 2);
  assert.equal(dec.extensions[0].id, 1);
  assert.equal(dec.extensions[0].payload.byteLength, 5);
  assert.equal(dec.extensions[1].id, 2);
  assert.equal(dec.extensions[1].payload.byteLength, 2);
});

test("decodes SNAPSHOT u16 fixture with odd vertex count padding", () => {
  const exp = manifest.snapshot_u16;
  const dec = decodeServerMessage(readFixture("snapshot_u16"), { quant: exp.quant });
  checkSnapshot(dec, exp, 5e-5);
});

test("decodes SNAPSHOT with larger forward-compat record strides", () => {
  const exp = manifest.snapshot_ext_strides;
  const dec = decodeServerMessage(readFixture("snapshot_ext_strides"), {
    records: exp.records,
  });
  checkSnapshot(dec, exp, 1e-6);
});

test("decodes VERTEX_ATTR fixture", () => {
  const exp = manifest.vertex_attr;
  const dec = decodeServerMessage(readFixture("vertex_attr"));
  assert.equal(dec.type, MSG.VERTEX_ATTR);
  assert.equal(dec.topo_epoch, exp.topo_epoch);
  assert.equal(dec.n_verts, exp.n_verts);
  assert.deepEqual(Array.from(dec.attrs), exp.attrs);
});

test("encodes INPUT and COMMAND matching Python golden fixtures byte-for-byte", () => {
  const expInp = manifest.input;
  const jsInp = encodeInput(expInp);
  assert.equal(jsInp.byteLength, 72);
  assert.deepEqual(
    Buffer.from(jsInp),
    fs.readFileSync(path.join(FIXTURES_DIR, expInp.file))
  );

  const expCmd = manifest.command;
  const jsCmd = encodeCommand(expCmd.seq, expCmd.payload, expCmd.flags);
  assert.deepEqual(
    Buffer.from(jsCmd),
    fs.readFileSync(path.join(FIXTURES_DIR, expCmd.file))
  );
});

test("Python reference codec unpacks JS-encoded INPUT and COMMAND", () => {
  const jsInp = encodeInput({
    seq: 321,
    client_ms: 654321,
    ray_origin: [0.1, 0.5, 1.2],
    ray_dir: [0.0, -0.1, -0.9949874],
    cam_forward: [0.0, 0.0, -1.0],
    depth_offset: 0.375,
    buttons: 2,
    modifiers: 5,
    tool: 15,
    view_frame: 888,
    pick_vertex: 42,
    pick_epoch: 3,
  });
  const jsCmd = encodeCommand(322, { cmd: "set_toughness", value: 1.1 });

  const pyExe = path.resolve(__dirname, "..", "..", ".venv", "Scripts", "python.exe");
  const script = `
import sys, json
sys.path.insert(0, sys.argv[1])
from protocol_ref import unpack_input, unpack_command
inp = unpack_input(bytes.fromhex(sys.argv[2]))
cmd = unpack_command(bytes.fromhex(sys.argv[3]))
print(json.dumps({
    "inp": {
        "seq": inp.seq, "client_ms": inp.client_ms,
        "ray_origin": list(inp.ray_origin), "ray_dir": list(inp.ray_dir),
        "cam_forward": list(inp.cam_forward), "depth_offset": inp.depth_offset,
        "buttons": inp.buttons, "modifiers": inp.modifiers, "tool": inp.tool,
        "view_frame": inp.view_frame, "pick_vertex": inp.pick_vertex,
        "pick_epoch": inp.pick_epoch,
    },
    "cmd": {"seq": cmd.seq, "payload": cmd.payload}
}))
`;
  const out = execFileSync(
    pyExe,
    [
      "-c",
      script,
      __dirname,
      Buffer.from(jsInp).toString("hex"),
      Buffer.from(jsCmd).toString("hex"),
    ],
    { encoding: "utf8" }
  );
  const parsed = JSON.parse(out);
  assert.equal(parsed.inp.seq, 321);
  assert.equal(parsed.inp.client_ms, 654321);
  assertFloatArrayClose(parsed.inp.ray_origin, [0.1, 0.5, 1.2], 1e-6);
  assertFloatArrayClose(parsed.inp.ray_dir, [0.0, -0.1, -0.9949874], 1e-6);
  assert.equal(parsed.inp.depth_offset, 0.375);
  assert.equal(parsed.inp.buttons, 2);
  assert.equal(parsed.inp.modifiers, 5);
  assert.equal(parsed.inp.tool, 15);
  assert.equal(parsed.inp.view_frame, 888);
  assert.equal(parsed.inp.pick_vertex, 42);
  assert.equal(parsed.inp.pick_epoch, 3);
  assert.equal(parsed.cmd.seq, 322);
  assert.deepEqual(parsed.cmd.payload, { cmd: "set_toughness", value: 1.1 });
});

test("rejects wrong protocol version with VersionMismatchError", () => {
  const bad = new Uint8Array([2, MSG.HELLO, 0, 0, 123, 125]);
  assert.throws(() => decodeServerMessage(bad), VersionMismatchError);
});
