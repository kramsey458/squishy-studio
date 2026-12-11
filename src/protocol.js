/**
 * Squishy Studio wire protocol v1 codec (browser + Node ES module).
 * Implements docs/PROTOCOL.md verbatim.
 */

export const PROTOCOL_VERSION = 1;

export const MSG = Object.freeze({
  HELLO: 0x01,
  TOPOLOGY: 0x02,
  SNAPSHOT: 0x03,
  TOPO_DIFF: 0x04,
  VERTEX_ATTR: 0x05,
  SCENE: 0x06,
  STATUS: 0x07,
  STATS: 0x08,
  REPLY: 0x09,
  METRICS: 0x0a,
  INPUT: 0x81,
  COMMAND: 0x82,
});

export const TOPO_FLAG = Object.freeze({
  RESYNC: 1 << 0,
  CONTINUES: 1 << 1,
});

export const SNAP_FLAG = Object.freeze({
  U16_POS: 1 << 0,
  HITCH: 1 << 1,
  ROLLBACK: 1 << 2,
  DISCONTINUITY: 1 << 3,
  DROPPED_EVENTS: 1 << 4,
});

export const BODY_FLAG = Object.freeze({
  GRABBED: 1 << 0,
  TORN: 1 << 1,
  SUPPORT: 1 << 2,
  POSE_ACTIVE: 1 << 3,
});

export const PROP_FLAG = Object.freeze({
  HELD: 1 << 0,
  ASLEEP: 1 << 1,
  NEW: 1 << 2,
});

export const BTN = Object.freeze({
  ACT: 1 << 0,
  CANCEL: 1 << 1,
});

export const MOD = Object.freeze({
  SHIFT: 1 << 0,
  CTRL: 1 << 1,
  ALT: 1 << 2,
});

export const MARKER_KIND = Object.freeze({
  PIN: 0,
  GRAB: 1,
  ANCHOR: 2,
  FAN: 3,
  VORTEX: 4,
  RAY_HIT: 5,
  CHARGE: 6, // charged throw (docs/PROTOCOL.md section 8.3): target = [charge 0..1, launch speed m/s, hold s]
});

export const EVENT_TYPE = Object.freeze({
  IMPACT: 1,
  TEAR: 2,
  STATE: 3,
  TOOL: 4,
  HEAL: 5,
  ROLLBACK: 6,
  UNLOCK: 7,
  PROP_SPAWN: 8,
  PROP_REMOVE: 9,
  SLIVER: 10,
  PROP_IMPACT: 11,
  // Addition for the force economy (additive, version 1; docs/PROTOCOL.md §6)
  REWARD: 12,
  // Addition for the Range (additive, version 1; docs/PROTOCOL.md §10)
  RANGE: 13,
});

/** SNAPSHOT trailing extension section IDs (additive, version 1). */
export const EXT_ID = Object.freeze({
  DETACHED_LIMBS: 0x0101,
  RANGE_SLABS: 0x0102,
  RANGE_FAR: 0x0103,
  RANGE_ACTS: 0x0104,
  RANGE_MACHINE: 0x0110, // his machine on his track: the piece that acts on him now (server/machine.py)
  RANGE_PILOT: 0x0105,
});

/** The Far Field's ground bands by their wire id (server/range_far.py BAND_IDS). */
export const FAR_BANDS = Object.freeze(["yard", "turf", "pond", "meadow", "ice", "hills"]);
/** The Far Field's flags (server/range_far.py FLAG_*). */
export const FAR_FLAG = Object.freeze({ TOUCH: 1, WATER: 2, IN_HILL: 4, UPDRAFT: 8, SKID: 16, ARMED: 32, POP: 64 });

export const SLAB_MAT = Object.freeze(["cardboard", "glass", "wood", "brick"]);

/**
 * Reason bits of a `reward` event (EVENT_TYPE.REWARD): `ev.a` bits 0..15.
 * Bits 16..23 hold the combo count, bits 24..31 the freshness (255 = full pay).
 */
export const REWARD_FLAG = Object.freeze({
  HIT: 1 << 0,
  PUSH: 1 << 1,
  STRETCH: 1 << 2,
  TEAR: 1 << 3,
  NEW_WAY: 1 << 4,
  RECORD: 1 << 5,
  COMBO: 1 << 6,
  AIR: 1 << 7,
  TIRED: 1 << 8,
  IDLE: 1 << 9,
});
export const REWARD_COMBO_SHIFT = 16;
export const REWARD_FRESH_SHIFT = 24;

export const CLOSE_CODE = Object.freeze({
  REPLACED: 4001,
  VERSION: 4002,
  LIMIT_OR_MALFORMED: 4004,
});

export const DEFAULT_RECORDS = Object.freeze({
  body: 16,
  prop: 32,
  marker: 28,
  event: 44,
});

export const DEFAULT_QUANT = Object.freeze({
  min: [-1.4, -0.2, -1.0],
  max: [1.4, 1.7, 1.0],
});

const textDecoder = new TextDecoder("utf-8");
const textEncoder = new TextEncoder();

export class ProtocolError extends Error {
  /** @param {string} message */
  constructor(message) {
    super(message);
    this.name = "ProtocolError";
  }
}

export class VersionMismatchError extends ProtocolError {
  /** @param {number} version */
  constructor(version) {
    super(`Unsupported protocol version: ${version}`);
    this.name = "VersionMismatchError";
    this.version = version;
  }
}

/** @param {number} n */
export function pad4(n) {
  return (n + 3) & ~3;
}

/**
 * Normalise an ArrayBuffer or Uint8Array into { buffer, byteOffset, byteLength, view }.
 * @param {ArrayBuffer | ArrayBufferView} input
 */
function toView(input) {
  if (input instanceof ArrayBuffer) {
    return {
      buffer: input,
      byteOffset: 0,
      byteLength: input.byteLength,
      view: new DataView(input, 0, input.byteLength),
    };
  }
  if (ArrayBuffer.isView(input)) {
    return {
      buffer: input.buffer,
      byteOffset: input.byteOffset,
      byteLength: input.byteLength,
      view: new DataView(input.buffer, input.byteOffset, input.byteLength),
    };
  }
  throw new ProtocolError("Expected ArrayBuffer or ArrayBufferView");
}

/**
 * Skip and validate trailing extension sections (§1.5 rule 2).
 * @param {DataView} view
 * @param {number} offset
 * @returns {Array<{id: number, reserved: number, payload: Uint8Array}>}
 */
function skipExtensions(view, offset) {
  let off = pad4(offset);
  const len = view.byteLength;
  const exts = [];
  while (off < len) {
    if (off + 8 > len) {
      throw new ProtocolError(`Truncated extension header at ${off}`);
    }
    const id = view.getUint16(off, true);
    const reserved = view.getUint16(off + 2, true);
    const byteLength = view.getUint32(off + 4, true);
    off += 8;
    if (off + byteLength > len) {
      throw new ProtocolError(`Truncated extension payload (id=${id}, len=${byteLength}) at ${off}`);
    }
    exts.push({
      id,
      reserved,
      payload: new Uint8Array(view.buffer, view.byteOffset + off, byteLength),
    });
    off = pad4(off + byteLength);
  }
  return exts;
}

/**
 * Read a little-endian Uint32Array slice (zero-copy when aligned).
 * @param {DataView} view
 * @param {number} off
 * @param {number} count
 */
function readU32(view, off, count) {
  const bytes = count * 4;
  if (off + bytes > view.byteLength) {
    throw new ProtocolError(`Truncated u32[${count}] at ${off}`);
  }
  const absOff = view.byteOffset + off;
  if ((absOff & 3) === 0) {
    return new Uint32Array(view.buffer, absOff, count);
  }
  const out = new Uint32Array(count);
  for (let i = 0; i < count; i++) out[i] = view.getUint32(off + i * 4, true);
  return out;
}

/**
 * Read a little-endian Float32Array slice (zero-copy when aligned).
 * @param {DataView} view
 * @param {number} off
 * @param {number} count
 */
function readF32(view, off, count) {
  const bytes = count * 4;
  if (off + bytes > view.byteLength) {
    throw new ProtocolError(`Truncated f32[${count}] at ${off}`);
  }
  const absOff = view.byteOffset + off;
  if ((absOff & 3) === 0) {
    return new Float32Array(view.buffer, absOff, count);
  }
  const out = new Float32Array(count);
  for (let i = 0; i < count; i++) out[i] = view.getFloat32(off + i * 4, true);
  return out;
}

/**
 * Read a little-endian Uint16Array slice (zero-copy when aligned).
 * @param {DataView} view
 * @param {number} off
 * @param {number} count
 */
function readU16(view, off, count) {
  const bytes = count * 2;
  if (off + bytes > view.byteLength) {
    throw new ProtocolError(`Truncated u16[${count}] at ${off}`);
  }
  const absOff = view.byteOffset + off;
  if ((absOff & 1) === 0) {
    return new Uint16Array(view.buffer, absOff, count);
  }
  const out = new Uint16Array(count);
  for (let i = 0; i < count; i++) out[i] = view.getUint16(off + i * 2, true);
  return out;
}

/**
 * Read a Uint8Array slice.
 * @param {DataView} view
 * @param {number} off
 * @param {number} count
 */
function readU8(view, off, count) {
  if (off + count > view.byteLength) {
    throw new ProtocolError(`Truncated u8[${count}] at ${off}`);
  }
  return new Uint8Array(view.buffer, view.byteOffset + off, count);
}

/**
 * Dequantise u16 positions into Float32Array per §2.1.
 * @param {Uint16Array} qpos
 * @param {{min: number[], max: number[]}} quant
 * @param {Float32Array} [out]
 * @returns {Float32Array}
 */
export function dequantizePositions(qpos, quant, out) {
  const n = qpos.length;
  const dst = out && out.length >= n ? out : new Float32Array(n);
  const min0 = quant.min[0];
  const min1 = quant.min[1];
  const min2 = quant.min[2];
  const s0 = (quant.max[0] - min0) / 65535.0;
  const s1 = (quant.max[1] - min1) / 65535.0;
  const s2 = (quant.max[2] - min2) / 65535.0;
  for (let i = 0; i < n; i += 3) {
    dst[i] = min0 + qpos[i] * s0;
    dst[i + 1] = min1 + qpos[i + 1] * s1;
    dst[i + 2] = min2 + qpos[i + 2] * s2;
  }
  return dst;
}

/**
 * Decode any server-to-client message.
 * @param {ArrayBuffer | ArrayBufferView} input
 * @param {{records?: {body?: number, prop?: number, marker?: number, event?: number}, quant?: {min: number[], max: number[]}}} [opts]
 */
export function decodeServerMessage(input, opts = {}) {
  const { view, byteLength } = toView(input);
  if (byteLength < 4) {
    throw new ProtocolError(`Message shorter than 4 bytes: ${byteLength}`);
  }
  const version = view.getUint8(0);
  if (version !== PROTOCOL_VERSION) {
    throw new VersionMismatchError(version);
  }
  const type = view.getUint8(1);
  const flags = view.getUint16(2, true);

  switch (type) {
    case MSG.HELLO:
    case MSG.SCENE:
    case MSG.STATUS:
    case MSG.STATS:
    case MSG.REPLY:
    case MSG.METRICS: {
      const bytes = new Uint8Array(view.buffer, view.byteOffset + 4, byteLength - 4);
      const payload = JSON.parse(textDecoder.decode(bytes));
      return { type, flags, payload };
    }
    case MSG.TOPOLOGY:
      return decodeTopology(view, flags);
    case MSG.TOPO_DIFF:
      return decodeTopoDiff(view, flags);
    case MSG.SNAPSHOT:
      return decodeSnapshot(view, flags, opts);
    case MSG.VERTEX_ATTR:
      return decodeVertexAttr(view, flags);
    default:
      return {
        type,
        flags,
        raw: new Uint8Array(view.buffer, view.byteOffset + 4, byteLength - 4),
      };
  }
}

/**
 * @param {DataView} view
 * @param {number} flags
 */
function decodeTopology(view, flags) {
  if (view.byteLength < 24) {
    throw new ProtocolError("Truncated TOPOLOGY header");
  }
  const topo_epoch = view.getUint32(4, true);
  const n_verts = view.getUint32(8, true);
  const n_tris = view.getUint32(12, true);
  const n_bodies = view.getUint32(16, true);
  let off = 24;

  const tri = readU32(view, off, 3 * n_tris);
  off = pad4(off + 12 * n_tris);
  const rest_pos = readF32(view, off, 3 * n_verts);
  off = pad4(off + 12 * n_verts);
  const weld = readU32(view, off, n_verts);
  off = pad4(off + 4 * n_verts);
  const piece = readU16(view, off, n_verts);
  off = pad4(off + 2 * n_verts);
  const body = readU8(view, off, n_verts);
  off = pad4(off + n_verts);
  const part = readU8(view, off, n_verts);
  off = pad4(off + n_verts);
  const tri_material = readU8(view, off, n_tris);
  off = pad4(off + n_tris);

  const extensions = skipExtensions(view, off);
  return {
    type: MSG.TOPOLOGY,
    flags,
    topo_epoch,
    n_verts,
    n_tris,
    n_bodies,
    tri,
    rest_pos,
    weld,
    piece,
    body,
    part,
    tri_material,
    extensions,
  };
}

/**
 * @param {DataView} view
 * @param {number} flags
 */
function decodeTopoDiff(view, flags) {
  if (view.byteLength < 28) {
    throw new ProtocolError("Truncated TOPO_DIFF header");
  }
  const from_epoch = view.getUint32(4, true);
  const to_epoch = view.getUint32(8, true);
  const n_new_verts = view.getUint32(12, true);
  const n_tri_set = view.getUint32(16, true);
  const n_vert_set = view.getUint32(20, true);
  const tear_id = view.getUint32(24, true);
  let off = 28;

  const rest_pos = readF32(view, off, 3 * n_new_verts);
  off = pad4(off + 12 * n_new_verts);
  const weld = readU32(view, off, n_new_verts);
  off = pad4(off + 4 * n_new_verts);
  const parent = readU32(view, off, n_new_verts);
  off = pad4(off + 4 * n_new_verts);
  const tri_set = readU32(view, off, 5 * n_tri_set);
  off = pad4(off + 20 * n_tri_set);
  const vert_set = readU32(view, off, 4 * n_vert_set);
  off = pad4(off + 16 * n_vert_set);

  const extensions = skipExtensions(view, off);
  return {
    type: MSG.TOPO_DIFF,
    flags,
    from_epoch,
    to_epoch,
    n_new_verts,
    n_tri_set,
    n_vert_set,
    tear_id,
    rest_pos,
    weld,
    parent,
    tri_set,
    vert_set,
    extensions,
  };
}

/**
 * @param {DataView} view
 * @param {number} flags
 * @param {{records?: {body?: number, prop?: number, marker?: number, event?: number}, quant?: {min: number[], max: number[]}}} opts
 */
function decodeSnapshot(view, flags, opts) {
  if (view.byteLength < 68) {
    throw new ProtocolError("Truncated SNAPSHOT header");
  }
  const rec = opts.records || DEFAULT_RECORDS;
  const bodyStride = rec.body ?? DEFAULT_RECORDS.body;
  const propStride = rec.prop ?? DEFAULT_RECORDS.prop;
  const markerStride = rec.marker ?? DEFAULT_RECORDS.marker;
  const eventStride = rec.event ?? DEFAULT_RECORDS.event;
  if (bodyStride < 16 || propStride < 32 || markerStride < 28 || eventStride < 44) {
    throw new ProtocolError("Record stride smaller than v1 minimum");
  }

  const frame = view.getUint32(4, true);
  const topo_epoch = view.getUint32(8, true);
  const last_input_seq = view.getUint32(12, true);
  const sim_time = view.getFloat64(16, true);
  const server_time = view.getFloat64(24, true);
  const time_scale = view.getFloat32(32, true);
  const frame_ms = view.getFloat32(36, true);
  const gravity = [
    view.getFloat32(40, true),
    view.getFloat32(44, true),
    view.getFloat32(48, true),
  ];
  const n_verts = view.getUint32(52, true);
  const n_bodies = view.getUint16(56, true);
  const n_anchors = view.getUint16(58, true);
  const n_props = view.getUint16(60, true);
  const n_markers = view.getUint16(62, true);
  const n_events = view.getUint16(64, true);
  const substeps = view.getUint16(66, true);

  let off = 68;

  // Bodies
  if (off + n_bodies * bodyStride > view.byteLength) {
    throw new ProtocolError("Truncated SNAPSHOT bodies");
  }
  const bodies = new Array(n_bodies);
  for (let i = 0; i < n_bodies; i++) {
    bodies[i] = {
      body: view.getUint8(off),
      state: view.getUint8(off + 1),
      preset: view.getUint8(off + 2),
      flags: view.getUint8(off + 3),
      tear_progress: view.getFloat32(off + 4, true),
      core_speed: view.getFloat32(off + 8, true),
      n_pieces: view.getUint16(off + 12, true),
      core_piece: view.getUint16(off + 14, true),
    };
    off += bodyStride;
  }
  off = pad4(off);

  // Positions
  const quantized = (flags & SNAP_FLAG.U16_POS) !== 0;
  let pos;
  if (quantized) {
    const qpos = readU16(view, off, 3 * n_verts);
    off = pad4(off + 6 * n_verts);
    pos = dequantizePositions(qpos, opts.quant || DEFAULT_QUANT);
  } else {
    pos = readF32(view, off, 3 * n_verts);
    off += 12 * n_verts;
  }

  // Anchors
  const anchors = readF32(view, off, 3 * n_anchors);
  off += 12 * n_anchors;

  // Props
  if (off + n_props * propStride > view.byteLength) {
    throw new ProtocolError("Truncated SNAPSHOT props");
  }
  const props = new Array(n_props);
  for (let i = 0; i < n_props; i++) {
    props[i] = {
      prop: view.getUint16(off, true),
      kind: view.getUint8(off + 2),
      flags: view.getUint8(off + 3),
      pos: [
        view.getFloat32(off + 4, true),
        view.getFloat32(off + 8, true),
        view.getFloat32(off + 12, true),
      ],
      quat: [
        view.getFloat32(off + 16, true),
        view.getFloat32(off + 20, true),
        view.getFloat32(off + 24, true),
        view.getFloat32(off + 28, true),
      ],
    };
    off += propStride;
  }
  off = pad4(off);

  // Markers
  if (off + n_markers * markerStride > view.byteLength) {
    throw new ProtocolError("Truncated SNAPSHOT markers");
  }
  const markers = new Array(n_markers);
  for (let i = 0; i < n_markers; i++) {
    markers[i] = {
      slot: view.getUint16(off, true),
      kind: view.getUint16(off + 2, true),
      point: [
        view.getFloat32(off + 4, true),
        view.getFloat32(off + 8, true),
        view.getFloat32(off + 12, true),
      ],
      target: [
        view.getFloat32(off + 16, true),
        view.getFloat32(off + 20, true),
        view.getFloat32(off + 24, true),
      ],
    };
    off += markerStride;
  }
  off = pad4(off);

  // Events
  if (off + n_events * eventStride > view.byteLength) {
    throw new ProtocolError("Truncated SNAPSHOT events");
  }
  const events = new Array(n_events);
  for (let i = 0; i < n_events; i++) {
    events[i] = {
      type: view.getUint8(off),
      body: view.getUint8(off + 1),
      reserved: view.getUint16(off + 2, true),
      a: view.getUint32(off + 4, true),
      b: view.getUint32(off + 8, true),
      pos: [
        view.getFloat32(off + 12, true),
        view.getFloat32(off + 16, true),
        view.getFloat32(off + 20, true),
      ],
      vec: [
        view.getFloat32(off + 24, true),
        view.getFloat32(off + 28, true),
        view.getFloat32(off + 32, true),
      ],
      magnitude: view.getFloat32(off + 36, true),
      param: view.getFloat32(off + 40, true),
    };
    off += eventStride;
  }
  off = pad4(off);

  const extensions = skipExtensions(view, off);
  let detached_limbs = null;
  let slabs = null;
  let far = null;
  let acts = null;
  let machine = null;
  let pilot = null;
  for (let i = 0; i < extensions.length; i++) {
    if (extensions[i].id === EXT_ID.DETACHED_LIMBS) {
      detached_limbs = decodeDetachedLimbsExt(extensions[i].payload);
    } else if (extensions[i].id === EXT_ID.RANGE_SLABS) {
      slabs = decodeRangeSlabsExt(extensions[i].payload);
    } else if (extensions[i].id === EXT_ID.RANGE_FAR) {
      far = decodeRangeFarExt(extensions[i].payload);
    } else if (extensions[i].id === EXT_ID.RANGE_ACTS) {
      acts = decodeRangeActsExt(extensions[i].payload);
    } else if (extensions[i].id === EXT_ID.RANGE_MACHINE) {
      machine = decodeRangeMachineExt(extensions[i].payload);
    } else if (extensions[i].id === EXT_ID.RANGE_PILOT) {
      pilot = decodeRangePilotExt(extensions[i].payload);
    }
  }
  return {
    type: MSG.SNAPSHOT,
    flags,
    quantized,
    frame,
    topo_epoch,
    last_input_seq,
    sim_time,
    server_time,
    time_scale,
    frame_ms,
    gravity,
    n_verts,
    substeps,
    bodies,
    pos,
    anchors,
    props,
    markers,
    events,
    extensions,
    detached_limbs,
    slabs,
    far,
    acts,
    machine,
    pilot,
  };
}

/** The kinds of his machine's pieces by their wire index (server/machine.py ACT_KINDS). */
export const MACHINE_KINDS = Object.freeze(["", "kicker", "spring", "ramp", "fan", "tramp", "balloons", "rocket", "cannon", "rollers", "stretcher", "whirler", "deck", "pump", "press", "wobbler", "tube", "seesaw", "zipline", "button", "weight", "conveyor"]);

/**
 * Decode an EXT_ID.RANGE_MACHINE (0x0110) extension payload: the piece of his machine that acts on
 * him now (server/machine.py MachineRun.pack, "<HBBff"). id 0: none.
 * @param {Uint8Array} payload
 * @returns {null | {id: number, kind: string, stage: number, value: number, t: number}}
 */
export function decodeRangeMachineExt(payload) {
  if (!payload || payload.byteLength < 12) return null;
  const v = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  const k = v.getUint8(2);
  const out = { id: v.getUint16(0, true), kind: MACHINE_KINDS[k] || "", stage: v.getUint8(3), value: v.getFloat32(4, true), t: v.getFloat32(8, true), sparks: [], live: null };
  // The contraption (contraption-1): the sparks on their wires [from, to, 0..1], then the parts that
  // moved {id: [state, a, b, c]}
  let o = 12;
  if (payload.byteLength >= o + 1) {
    const n = v.getUint8(o);
    o += 1;
    for (let i = 0; i < n && o + 8 <= payload.byteLength; i++, o += 8) out.sparks.push([v.getUint16(o, true), v.getUint16(o + 2, true), v.getFloat32(o + 4, true)]);
    if (o + 1 <= payload.byteLength) {
      const m = v.getUint8(o);
      o += 1;
      out.live = {};
      for (let i = 0; i < m && o + 16 <= payload.byteLength; i++, o += 16) {
        out.live[v.getUint16(o, true)] = [v.getUint8(o + 2), v.getFloat32(o + 4, true), v.getFloat32(o + 8, true), v.getFloat32(o + 12, true)];
      }
    }
  }
  return out;
}

/**
 * Decode an EXT_ID.DETACHED_LIMBS (0x0101) extension payload into real soft-body limb vertex streams.
 * @param {Uint8Array} payload
 * @returns {Array<{body: number, part: number, n_surf: number, seam_end: number[], seam_axis: number[], seam_radius: number, pos: Float32Array}>}
 */
export function decodeDetachedLimbsExt(payload) {
  if (!payload || payload.byteLength < 4) return [];
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  const nLimbs = view.getUint16(0, true);
  let off = 4;
  const out = [];
  for (let i = 0; i < nLimbs; i++) {
    if (off + 32 > payload.byteLength) break;
    const body = view.getUint8(off);
    const part = view.getUint8(off + 1);
    const n_surf = view.getUint16(off + 2, true);
    const seam_end = [
      view.getFloat32(off + 4, true),
      view.getFloat32(off + 8, true),
      view.getFloat32(off + 12, true),
    ];
    const seam_axis = [
      view.getFloat32(off + 16, true),
      view.getFloat32(off + 20, true),
      view.getFloat32(off + 24, true),
    ];
    const seam_radius = view.getFloat32(off + 28, true);
    off += 32;
    const nFloats = n_surf * 3;
    const nBytes = nFloats * 4;
    if (off + nBytes > payload.byteLength) break;
    const absOff = payload.byteOffset + off;
    let pos;
    if ((absOff & 3) === 0) {
      pos = new Float32Array(payload.buffer, absOff, nFloats);
    } else {
      pos = new Float32Array(nFloats);
      for (let k = 0; k < nFloats; k++) pos[k] = view.getFloat32(off + k * 4, true);
    }
    off += nBytes;
    out.push({ body, part, n_surf, seam_end, seam_axis, seam_radius, pos });
  }
  return out;
}

/**
 * Decode an EXT_ID.RANGE_FAR (0x0103) extension payload: the Far Field's state of this snapshot
 * (server/range_far.py FarField.pack, docs/PROTOCOL.md). ``x0`` and ``y0`` are the moving origin:
 * each place of this snapshot is in the solver's frame, and the true place is the place plus
 * (x0, y0). They are float64 on the wire, so the true place is exact at any distance.
 * @param {Uint8Array} payload
 * @returns {null | {x0: number, y0: number, tense: number, stretch: number, catch: number, rho: number,
 *   speed: number, rail: number, band: string, flags: number, catchLap: number, catchIdx: number,
 *   e: number, gale: number, gust: number}}
 */
export function decodeRangeFarExt(payload) {
  if (!payload || payload.byteLength < 52) return null;
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  const band = view.getUint8(40);
  return {
    x0: view.getFloat64(0, true),
    y0: view.getFloat64(8, true),
    tense: view.getFloat32(16, true),
    stretch: view.getFloat32(20, true),
    catch: view.getFloat32(24, true), // the share of the catch's pull that is done, or -1
    rho: view.getFloat32(28, true),
    speed: view.getFloat32(32, true),
    rail: view.getFloat32(36, true), // the share of the rail that is behind him, or -1
    band: FAR_BANDS[band] || "yard",
    flags: view.getUint8(41),
    catchLap: view.getUint8(42),
    catchIdx: view.getUint8(43),
    e: view.getFloat32(44, true),
    gale: view.getInt8(48), // the highest cloud deck under him, or -1
    gust: view.getUint8(49) / 255, // the strength of the wind over the field now (1 to 0)
    crew: view.getUint8(50), // the Band Crew's level: more laps with stretch catchers
  };
}

/**
 * Decode an EXT_ID.RANGE_PILOT (0x0105) extension payload: the steered flight in this snapshot
 * (server/range_pilot.py Pilot.pack, docs/PROTOCOL.md). The server sends it in flight and while a
 * rocket is on his back.
 * @param {Uint8Array} payload
 */
export function decodeRangePilotExt(payload) {
  if (!payload || payload.byteLength < 8) return null;
  const pitch = payload[0] > 127 ? payload[0] - 256 : payload[0];
  const flags = payload[3];
  return {
    pitch: pitch / 127, // the tip of now: -1 nose down .. +1 nose up
    stall: payload[1] / 255, // the stall that shows on his body
    fuel: payload[2] / 255, // the booster's fuel share
    burn: (flags & 1) !== 0,
    booster: (flags & 2) !== 0, // a booster or a rocket is on his back
    pitchKey: (flags & 4) !== 0,
    spread: (flags & 8) !== 0,
    tier: payload[4], // the booster tier (0 = none)
    deploy: payload[5] / 255, // how much of the wing is open
  };
}

/**
 * Decode an EXT_ID.RANGE_ACTS (0x0104) extension payload: Boop's acts in this snapshot
 * (server/range_acts.py Acts.pack, docs/PROTOCOL.md). The server sends it while an act is live and
 * for a short time after it. Each level is 0 to 1.
 * @param {Uint8Array} payload
 * @returns {null | {curl: number, brace: number, pop: number, store: number, ball: boolean,
 *   curlKey: boolean, braceKey: boolean, pops: number, power: number}}
 */
export function decodeRangeActsExt(payload) {
  if (!payload || payload.byteLength < 8) return null;
  const flags = payload[4];
  return {
    curl: payload[0] / 255,
    brace: payload[1] / 255,
    pop: payload[2] / 255, // the pop of now: 1 at its start, 0 at its end
    store: payload[3] / 255, // the energy of the squash that the pop gives back
    ball: (flags & 1) !== 0, // the ball is ready: the next surface gives a pop
    curlKey: (flags & 2) !== 0,
    braceKey: (flags & 4) !== 0,
    pops: payload[5], // a count (mod 256): a change is a new pop
    power: payload[6] / 255, // the energy that the pop of now gave back
  };
}

/**
 * Decode an EXT_ID.RANGE_SLABS (0x0102) extension payload into real physical barrier slabs.
 * @param {Uint8Array} payload
 * @returns {Array<{id: number, mat_id: number, mat: string, flags: number, pos: number[], half: number[], quat: number[], fold_rad: number}>}
 */
export function decodeRangeSlabsExt(payload) {
  if (!payload || payload.byteLength < 4) return [];
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  const nSlabs = view.getUint16(0, true);
  let off = 4;
  const out = [];
  for (let i = 0; i < nSlabs; i++) {
    if (off + 48 > payload.byteLength) break;
    const id = view.getUint16(off, true);
    const mat_id = view.getUint8(off + 2);
    const flags = view.getUint8(off + 3);
    const pos = [
      view.getFloat32(off + 4, true),
      view.getFloat32(off + 8, true),
      view.getFloat32(off + 12, true),
    ];
    const half = [
      view.getFloat32(off + 16, true),
      view.getFloat32(off + 20, true),
      view.getFloat32(off + 24, true),
    ];
    const quat = [
      view.getFloat32(off + 28, true),
      view.getFloat32(off + 32, true),
      view.getFloat32(off + 36, true),
      view.getFloat32(off + 40, true),
    ];
    const fold_rad = view.getFloat32(off + 44, true);
    off += 48;
    out.push({
      id,
      mat_id,
      mat: SLAB_MAT[mat_id] || "brick",
      flags,
      pos,
      half,
      quat,
      fold_rad,
    });
  }
  return out;
}

/**
 * @param {DataView} view
 * @param {number} flags
 */
function decodeVertexAttr(view, flags) {
  if (view.byteLength < 12) {
    throw new ProtocolError("Truncated VERTEX_ATTR header");
  }
  const topo_epoch = view.getUint32(4, true);
  const n_verts = view.getUint32(8, true);
  const attrs = readU8(view, 12, 4 * n_verts);
  const extensions = skipExtensions(view, 12 + 4 * n_verts);
  return {
    type: MSG.VERTEX_ATTR,
    flags,
    topo_epoch,
    n_verts,
    attrs,
    extensions,
  };
}

/**
 * Encode a 72-byte INPUT message (§3.1).
 * @param {{
 *   seq: number,
 *   client_ms: number,
 *   ray_origin: number[],
 *   ray_dir: number[],
 *   cam_forward: number[],
 *   depth_offset: number,
 *   buttons: number,
 *   modifiers: number,
 *   tool: number,
 *   view_frame: number,
 *   pick_vertex?: number,
 *   pick_epoch?: number,
 *   flags?: number,
 * }} input
 * @returns {ArrayBuffer}
 */
export function encodeInput(input) {
  const buf = new ArrayBuffer(72);
  const v = new DataView(buf);
  v.setUint8(0, PROTOCOL_VERSION);
  v.setUint8(1, MSG.INPUT);
  v.setUint16(2, input.flags ?? 0, true);
  v.setUint32(4, input.seq >>> 0, true);
  v.setUint32(8, input.client_ms >>> 0, true);

  v.setFloat32(12, input.ray_origin[0], true);
  v.setFloat32(16, input.ray_origin[1], true);
  v.setFloat32(20, input.ray_origin[2], true);

  v.setFloat32(24, input.ray_dir[0], true);
  v.setFloat32(28, input.ray_dir[1], true);
  v.setFloat32(32, input.ray_dir[2], true);

  v.setFloat32(36, input.cam_forward[0], true);
  v.setFloat32(40, input.cam_forward[1], true);
  v.setFloat32(44, input.cam_forward[2], true);

  v.setFloat32(48, input.depth_offset, true);
  v.setUint16(52, input.buttons & 0xffff, true);
  v.setUint16(54, input.modifiers & 0xffff, true);
  v.setUint8(56, input.tool & 0xff);
  v.setUint8(57, 0);
  v.setUint8(58, 0);
  v.setUint8(59, 0);

  v.setUint32(60, input.view_frame >>> 0, true);
  v.setUint32(64, (input.pick_vertex ?? 0xffffffff) >>> 0, true);
  v.setUint32(68, (input.pick_epoch ?? 0) >>> 0, true);
  return buf;
}

/**
 * Encode a COMMAND message (§3.2).
 * @param {number} seq
 * @param {Record<string, unknown>} payload
 * @param {number} [flags=0]
 * @returns {ArrayBuffer}
 */
export function encodeCommand(seq, payload, flags = 0) {
  const jsonBytes = textEncoder.encode(JSON.stringify(payload));
  if (jsonBytes.byteLength > 16384) {
    throw new ProtocolError("COMMAND JSON exceeds 16 KiB limit");
  }
  const buf = new ArrayBuffer(8 + jsonBytes.byteLength);
  const v = new DataView(buf);
  v.setUint8(0, PROTOCOL_VERSION);
  v.setUint8(1, MSG.COMMAND);
  v.setUint16(2, flags, true);
  v.setUint32(4, seq >>> 0, true);
  new Uint8Array(buf, 8).set(jsonBytes);
  return buf;
}
