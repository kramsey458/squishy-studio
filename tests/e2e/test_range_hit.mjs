// Step 2 Hit tests: EXT_RANGE_SLABS decode/interp, deterministic KeyV half-speed replay,
// and worn-kit card advice (finding a). Pure Node ESM (no WebGL required).
import test from "node:test";
import assert from "node:assert/strict";

import { EXT_ID, decodeRangeSlabsExt } from "../../client/src/protocol.js";
import { ClientState } from "../../client/src/state.js";
import { RangeReplay, REPLAY_RATE, REPLAY_WINDOW_S } from "../../client/src/range_replay.js";
import { cardModel, causeLine } from "../../client/src/range_logic.js";

function packSlabsPayload(slabs) {
  const buf = new ArrayBuffer(4 + slabs.length * 48);
  const dv = new DataView(buf);
  dv.setUint16(0, slabs.length, true);
  dv.setUint16(2, 0, true);
  let off = 4;
  for (const s of slabs) {
    dv.setUint16(off, s.id, true);
    dv.setUint8(off + 2, s.mat_id);
    dv.setUint8(off + 3, s.flags);
    dv.setFloat32(off + 4, s.pos[0], true);
    dv.setFloat32(off + 8, s.pos[1], true);
    dv.setFloat32(off + 12, s.pos[2], true);
    dv.setFloat32(off + 16, s.half[0], true);
    dv.setFloat32(off + 20, s.half[1], true);
    dv.setFloat32(off + 24, s.half[2], true);
    dv.setFloat32(off + 28, s.quat[0], true);
    dv.setFloat32(off + 32, s.quat[1], true);
    dv.setFloat32(off + 36, s.quat[2], true);
    dv.setFloat32(off + 40, s.quat[3], true);
    dv.setFloat32(off + 44, s.fold_rad, true);
    off += 48;
  }
  return new Uint8Array(buf);
}

test("EXT_RANGE_SLABS decodes all 4 materials and ClientState interpolates pos, quat, and fold_rad", () => {
  assert.equal(EXT_ID.RANGE_SLABS, 0x0102);
  const payload = packSlabsPayload([
    { id: 1, mat_id: 0, flags: 1, pos: [10, 1, 0], half: [0.06, 0.3, 0.45], quat: [0, 0, 0, 1], fold_rad: 0.2 },
    { id: 2, mat_id: 1, flags: 2, pos: [11, 2, 0.2], half: [0.04, 0.2, 0.2], quat: [0, 0, 0, 1], fold_rad: 0.0 },
    { id: 3, mat_id: 2, flags: 0, pos: [12, 1.5, -0.1], half: [0.08, 0.4, 0.4], quat: [0, 0, 0, 1], fold_rad: 0.0 },
    { id: 4, mat_id: 3, flags: 2, pos: [13, 0.5, 0.1], half: [0.09, 0.18, 0.15], quat: [0, 0, 0, 1], fold_rad: 0.0 },
  ]);
  const decoded = decodeRangeSlabsExt(payload);
  assert.equal(decoded.length, 4);
  assert.deepEqual(
    decoded.map((s) => s.mat),
    ["cardboard", "glass", "wood", "brick"]
  );
  assert.ok(Math.abs(decoded[0].fold_rad - 0.2) < 1e-6);

  const st = new ClientState();
  st.applyHello({ limits: { max_verts: 64, max_tris: 64, max_bodies: 2 }, anchors: [] });
  st.applyTopology({
    flags: 0, topo_epoch: 1, n_verts: 2, n_tris: 0, n_bodies: 1,
    tri: new Uint32Array(0), rest_pos: new Float32Array(6), weld: new Uint32Array(2),
    piece: new Uint16Array(2), body: new Uint8Array(2), part: new Uint8Array(2), tri_material: new Uint8Array(0),
  });
  const baseSnap = {
    flags: 0, frame: 1, topo_epoch: 1, last_input_seq: 0, sim_time: 0.0, server_time: 0.0,
    time_scale: 1, frame_ms: 1, gravity: [0, -9.81, 0], n_verts: 2, substeps: 5,
    bodies: [], pos: new Float32Array(6), anchors: new Float32Array(0), props: [], markers: [], events: [],
    slabs: decoded,
  };
  st.applySnapshot(baseSnap, 100);
  const nextSlabs = decoded.map((s, i) => ({
    ...s,
    pos: [s.pos[0] + 2, s.pos[1] + 1, s.pos[2]],
    fold_rad: i === 0 ? 0.8 : 0.0,
  }));
  st.applySnapshot({ ...baseSnap, frame: 2, sim_time: 0.02, server_time: 0.02, slabs: nextSlabs }, 120);
  const f = st.sampleFrame(130); // alpha = 0.5
  assert.equal(f.slabs.length, 4);
  assert.ok(Math.abs(f.slabs[0].pos[0] - 11.0) < 1e-5);
  assert.ok(Math.abs(f.slabs[0].pos[1] - 1.5) < 1e-5);
  assert.ok(Math.abs(f.slabs[0].fold_rad - 0.5) < 1e-5);
});

test("RangeReplay slices the last 2.0 s, replays at 0.5x deterministically, and locks the camera still", () => {
  const rep = new RangeReplay({ windowS: REPLAY_WINDOW_S, rate: REPLAY_RATE });
  rep.beginRun();
  // Record 3.2 s of frames at 60 Hz with a barrier break event at t = 2.0 s
  for (let i = 0; i <= 192; i++) {
    const t = i / 60;
    if (i === 120) {
      rep.pushEvent({ type: 13, body: 0, a: 5, b: 1, pos: [10, 1, 0], vec: [1, 1, 1500], magnitude: 1.25, param: 0 });
    }
    rep.record(t, {
      frame: i,
      pos: Float32Array.from([t, 0.5, 0, t + 0.1, 0.6, 0]),
      anchors: Float32Array.from([t, 0.7, 0]),
      nAnchors: 1,
      bodies: [],
      gravity: [0, -9.81, 0],
      com: [t, 0.5, 0],
      vel: [8, 0, 0],
      hold: false,
      glide: 0,
      inFlight: true,
      detachedLimbs: [],
      slabs: i >= 120 ? [{ id: 1, mat_id: 3, mat: "brick", flags: 0, pos: [10 + (t - 2) * 5, 1, 0], half: [0.1, 0.2, 0.2], quat: [0, 0, 0, 1], fold_rad: 0 }] : [],
      broken: i >= 120 ? ["bricks"] : [],
      met: i >= 120 ? ["bricks"] : [],
      damage: i < 120 && i >= 115 ? { bricks: { share: 0.7, hit_t: 0, side: -1 } } : {},
    });
  }
  const nClip = rep.freeze();
  assert.ok(nClip >= 115 && nClip <= 125, `expected ~121 frames for 2.0s clip, got ${nClip}`);
  assert.ok(Math.abs(rep.durationS - 2.0) < 0.04, `clip duration=${rep.durationS}`);

  const camLock = { cx: 11.4, cy: 2.8, w: 10.0, h: 5.625 };
  assert.equal(rep.start(1000, camLock, { broken: ["bricks"], met: ["bricks"], damage: {} }), true);
  assert.deepEqual(rep.getState().cameraLock, camLock);

  // At 0.5x rate, 2.0 s of sim time takes 4.0 s of wall time!
  const sMid = rep.sample(3000); // +2.0 s wall -> +1.0 s sim (halfway through clip)
  assert.ok(sMid && !sMid.finished);
  assert.ok(Math.abs(sMid.progress - 0.5) < 0.03, `progress=${sMid.progress}`);
  assert.deepEqual(rep.getState().cameraLock, camLock); // camera stayed completely still

  // Step through entire clip deterministically and confirm the recorded break event fires exactly once
  rep.start(5000, camLock, { broken: ["bricks"], met: ["bricks"], damage: {} });
  let evCount = 0;
  let sawSlabs = false;
  let finishedAt = -1;
  for (let ms = 5000; ms <= 9500; ms += 50) {
    const out = rep.sample(ms);
    if (!out) break;
    evCount += out.events.length;
    if (out.frame.slabs && out.frame.slabs.length > 0) sawSlabs = true;
    if (out.finished) {
      finishedAt = ms - 5000;
      break;
    }
  }
  assert.equal(evCount, 1, "recorded hit event must replay exactly once");
  assert.equal(sawSlabs, true, "recorded physical slabs must replay");
  assert.ok(finishedAt >= 3950 && finishedAt <= 4100, `expected ~4000 ms half-speed playback, got ${finishedAt}`);
});

test("finding (a): causeLine and cardModel never advise a helmet when Boop already wears top helmet", () => {
  const walletEmpty = [
    { key: "helmet", level: 0, top: 2 },
    { key: "chestpad", level: 0, top: 2 },
    { key: "kneepads", level: 0, top: 2 },
  ];
  const wornFull = { helmet: 2, chestpad: 2, kneepads: 2 };
  const headKoFlight = { result: "ko", part: "head", why: "crush", goals: [] };
  const pelvisKoLaunch = { result: "ko", part: "pelvis", why: "crush_launch", goals: [] };

  // On free-kit Viaduct with full worn helmet (level 2), must NOT say "wear a helmet"!
  const lineViaduct = causeLine(headKoFlight, walletEmpty, wornFull, true);
  assert.ok(!/helmet/i.test(lineViaduct), `bad advice when wearing top helmet: ${lineViaduct}`);
  assert.ok(/flare|pull less/i.test(lineViaduct), lineViaduct);

  // Launch KO with full chestpad: must say "Pull less." (not "wear a vest" or "flare")
  const lineLaunch = causeLine(pelvisKoLaunch, walletEmpty, wornFull, true);
  assert.equal(lineLaunch, "Pull less.");

  // If the player explicitly took off the helmet on a paid stage, advising a helmet IS truthful;
  // on a free-kit course it points to the Loadout.
  const lineBarePaid = causeLine(headKoFlight, walletEmpty, { ...wornFull, helmet: 0 }, false);
  assert.match(lineBarePaid, /wear a helmet/i);
  const lineBareCourse = causeLine(headKoFlight, walletEmpty, { ...wornFull, helmet: 0 }, true);
  assert.match(lineBareCourse, /pick more armor in the Loadout/i);

  // cardModel passes worn & isCourse through cleanly
  const cm = cardModel({
    run: headKoFlight,
    eco: { kit: walletEmpty, next: [] },
    last: null,
    moneyCents: 0,
    levelIdx: 0,
    levelsOpen: 1,
    levelCount: 6,
    worn: wornFull,
    isCourse: true,
  });
  assert.ok(!/helmet/i.test(cm.line), cm.line);

  // Live-play Finding #2 & item 10: lowered free-course armor points to Loadout; maxed paid-stage
  // flight crush gives aim advice; Jelly tear appends firmer-material advice.
  const wornBare = { helmet: 0, chestpad: 0, kneepads: 0 };
  assert.equal(
    causeLine({ result: "ko", part: "head", why: "crush" }, [], wornBare, true),
    "Flare before impact, or pick more armor in the Loadout."
  );
  assert.equal(
    causeLine({ result: "ko", part: "pelvis", why: "crush_launch" }, [], wornBare, true),
    "Pull less, or pick more armor in the Loadout."
  );
  assert.equal(
    causeLine({ result: "ko", part: "head", why: "crush" }, [{ key: "helmet", level: 2, top: 2 }], wornFull, false),
    "Aim cleaner, or pull less."
  );
  const jellyTear = cardModel({
    run: { result: "pop", part: "arm_l", why: "tear_launch", goals: [] },
    eco: { kit: [{ key: "helmet", level: 2, top: 2 }], next: [] },
    last: {},
    moneyCents: 0,
    levelIdx: 5,
    levelsOpen: 6,
    levelCount: 6,
    materialsOpen: true,
    worn: wornFull,
    isCourse: false,
  });
  assert.equal(jellyTear.line, "Pull less. A firmer material holds together.");
});
