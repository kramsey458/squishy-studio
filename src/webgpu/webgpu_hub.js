// SPDX-License-Identifier: Apache-2.0
/**
 * Protocol v1 hub & WebGPU NeDO port for Squishy Studio.
 *
 * Implements docs/PROTOCOL.md v1 verbatim:
 *   - Connect lifecycle (§1.6): HELLO -> STATUS(loading*) -> STATUS(ready), SCENE, TOPOLOGY, VERTEX_ATTR -> SNAPSHOT*
 *   - Binary wire codecs compatible with client/src/protocol.js (decodeServerMessage / encodeCommand / encodeInput)
 *   - COMMAND (0x82) at bytes 4..7 seq + byte 8.. UTF-8 JSON, one REPLY (0x09) per command in seq order
 *   - INPUT (0x81, 72 bytes): ray pick against view_frame history, drag plane, GPU grab spring,
 *     capped flick-throw velocity, poke impulse, pin toggle, shift-anchor, cancel
 *   - Compact surface TOPOLOGY (1,528 verts, 3,052 tris), 10 live face anchors, markers, impact events, STATS
 *   - Always runs full self-contact + DAT + co-moving frame + safe overflow (never Tier A)
 *   - Pure WebGpuProtocolSession can be unit-tested in Node with zero GPU needed.
 */

import {
  BODY_FLAG,
  BTN,
  CLOSE_CODE,
  DEFAULT_QUANT,
  DEFAULT_RECORDS,
  EVENT_TYPE,
  MARKER_KIND,
  MOD,
  MSG,
  PROTOCOL_VERSION,
  SNAP_FLAG,
  TOPO_FLAG,
  pad4,
} from "../protocol.js";
import { MATERIAL_PRESETS_BY_ID, WebGpuNedoSolver } from "./solver.js";

const textEncoder = new TextEncoder();
const textDecoder = new TextDecoder("utf-8");

export const MAX_CLIENT_MSG_BYTES = 65536;
export const MAX_COMMAND_JSON_BYTES = 16384;
export const MIN_INPUT_BYTES = 72;

export const ROOM_MIN = Object.freeze([-1.2, 0.0, -0.8]);
export const ROOM_MAX = Object.freeze([1.2, 1.5, 0.8]);
export const DEFAULT_PART_NAMES = Object.freeze(["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"]);
export const ANCHOR_ORDER = Object.freeze([
  "head_centre",
  "eye_l", "eye_l_right", "eye_l_up",
  "eye_r", "eye_r_right", "eye_r_up",
  "mouth", "mouth_right", "mouth_up",
]);

export const WEBGPU_PRESETS = Object.freeze([
  { id: 0, name: "Jelly" },
  { id: 1, name: "Gummy" },
  { id: 2, name: "Rubber" },
  { id: 3, name: "Dough" },
]);

export const WEBGPU_TOOLS = Object.freeze([
  { id: 0, name: "grab", tier: 1, kind: "pointer" },
  { id: 1, name: "poke", tier: 1, kind: "pointer" },
  { id: 2, name: "pin", tier: 1, kind: "pointer" },
  { id: 7, name: "gravity_flip", tier: 2, kind: "command" },
  { id: 8, name: "zero_g", tier: 2, kind: "command" },
  { id: 9, name: "slow_motion", tier: 2, kind: "command" },
]);

/**
 * Adaptation tier ladder (direct-dispatch on every tier — zero indirect-K cliff on D3D12/Dawn):
 *   - T0..T4 maintain exact 1.0x real time (`substeps * dt == 1 / tickHz`) while progressively
 *     trimming solver iterations (10 -> 6 -> 4 -> 3) and WebGL2 render scale (1.0 -> 0.67).
 *   - T5..T6 enter smooth automatic slow-motion (0.6x -> 0.4x) with a quiet on-page cue so the
 *     session stays playable instead of ever kicking the player out.
 *   - Every tier keeps NeDO's trained substep dt = 1/300 s, full self-contact, tet-DAT,
 *     room-DAT, co-moving frame, and rigid Kabsch pre-move enabled (never Tier A).
 */
export const WEBGPU_ADAPT_TIERS = Object.freeze([
  Object.freeze({ id: 0, name: "T0 · 60Hz 5×10",       tickHz: 60, substeps: 5,  dt: 1 / 300, iterations: 10, predictorDatRounds: 5, renderScale: 1.00, autoSlowMo: false, slowMoScale: 1.0, minIters: 0, adaptScaleTol: 0.0, adaptGradTol: 0.0 }),
  Object.freeze({ id: 1, name: "T1 · 60Hz 5×6",        tickHz: 60, substeps: 5,  dt: 1 / 300, iterations: 6,  predictorDatRounds: 2, renderScale: 1.00, autoSlowMo: false, slowMoScale: 1.0, minIters: 0, adaptScaleTol: 0.0, adaptGradTol: 0.0 }),
  Object.freeze({ id: 2, name: "T2 · 60Hz 5×4",        tickHz: 60, substeps: 5,  dt: 1 / 300, iterations: 4,  predictorDatRounds: 2, renderScale: 0.85, autoSlowMo: false, slowMoScale: 1.0, minIters: 0, adaptScaleTol: 0.0, adaptGradTol: 0.0 }),
  Object.freeze({ id: 3, name: "T3 · 30Hz 10×4",       tickHz: 30, substeps: 10, dt: 1 / 300, iterations: 4,  predictorDatRounds: 2, renderScale: 0.75, autoSlowMo: false, slowMoScale: 1.0, minIters: 0, adaptScaleTol: 0.0, adaptGradTol: 0.0 }),
  Object.freeze({ id: 4, name: "T4 · 30Hz 10×3",       tickHz: 30, substeps: 10, dt: 1 / 300, iterations: 3,  predictorDatRounds: 2, renderScale: 0.67, autoSlowMo: false, slowMoScale: 1.0, minIters: 0, adaptScaleTol: 0.0, adaptGradTol: 0.0 }),
  Object.freeze({ id: 5, name: "T5 · 30Hz 6×3 (0.6×)", tickHz: 30, substeps: 6,  dt: 1 / 300, iterations: 3,  predictorDatRounds: 2, renderScale: 0.60, autoSlowMo: true,  slowMoScale: 0.6, minIters: 0, adaptScaleTol: 0.0, adaptGradTol: 0.0 }),
  Object.freeze({ id: 6, name: "T6 · 30Hz 4×3 (0.4×)", tickHz: 30, substeps: 4,  dt: 1 / 300, iterations: 3,  predictorDatRounds: 2, renderScale: 0.55, autoSlowMo: true,  slowMoScale: 0.4, minIters: 0, adaptScaleTol: 0.0, adaptGradTol: 0.0 }),
]);

export const TOO_SLOW_RT_THRESHOLD = 0.50;
export const TOO_SLOW_TICKS_THRESHOLD = 10.0;
export const TOO_SLOW_WARMUP_SEC = 2.0;
export const TOO_SLOW_CONSECUTIVE_WINDOWS = 4;

export function formatAdapterName(info) {
  if (!info || typeof info !== "object") return "WebGPU GPU";
  const desc = typeof info.description === "string" ? info.description.trim() : "";
  if (desc) return desc;
  const parts = [];
  for (const key of ["vendor", "architecture", "device"]) {
    const val = typeof info[key] === "string" ? info[key].trim() : "";
    if (val && !parts.some((p) => p.toLowerCase() === val.toLowerCase())) {
      parts.push(val);
    }
  }
  return parts.length ? parts.join(" ") : "WebGPU GPU (name hidden)";
}

/**
 * Pure, deterministic adaptation controller shared by WebGpuPort and unit/audit tests.
 * Steps down promptly when tick cost approaches or exceeds the tick period so
 * simulated time stays equal to wall time while leaving GPU headroom for rendering.
 */
export class WebGpuAdaptiveController {
  constructor(opts = {}) {
    this.tiers = opts.tiers || WEBGPU_ADAPT_TIERS;
    this.fixedTier = opts.fixedTier != null && Number.isInteger(opts.fixedTier)
      ? Math.max(0, Math.min(this.tiers.length - 1, opts.fixedTier))
      : null;
    this.tierIndex = this.fixedTier !== null ? this.fixedTier : Math.max(0, Math.min(this.tiers.length - 1, opts.initialTier ?? 0));
    this.tooSlowRtThreshold = opts.tooSlowRtThreshold ?? TOO_SLOW_RT_THRESHOLD;
    this.tooSlowTicksThreshold = opts.tooSlowTicksThreshold ?? TOO_SLOW_TICKS_THRESHOLD;
    this.tooSlowWarmupSec = opts.tooSlowWarmupSec ?? TOO_SLOW_WARMUP_SEC;
    this.tooSlowWindows = opts.tooSlowWindows ?? TOO_SLOW_CONSECUTIVE_WINDOWS;

    const initPeriod = 1000 / this.currentTier.tickHz;
    this.ewmaCostMs = initPeriod * 0.55;
    this.warmupTicks = opts.warmupTicks ?? 12;
    this.ticksObserved = 0;
    this.overBudgetStreak = 0;
    this.severeOverStreak = 0;
    this.underBudgetStreak = 0;
    this.cooldownTicks = 0;
    this.warmupSec = 0;
    this.tooSlowStreak = 0;
    this.tooSlowTriggered = false;
    this.tooSlowSuppressed = false;
    this.transitions = [];
  }

  get currentTier() {
    return this.tiers[this.tierIndex] || this.tiers[0];
  }

  _tierWork(tier) {
    const effK = tier.minIters > 0 ? (tier.minIters * 0.65 + tier.iterations * 0.35) : tier.iterations;
    return tier.substeps * effK;
  }

  get renderScale() {
    return this.currentTier.renderScale ?? 1.0;
  }

  get inAutoSlowMo() {
    return Boolean(this.currentTier.autoSlowMo);
  }

  get slowMoScale() {
    return this.currentTier.slowMoScale ?? 1.0;
  }

  setFixedTier(tierIdx) {
    if (tierIdx === null || tierIdx === undefined) {
      this.fixedTier = null;
      return this.currentTier;
    }
    const clamped = Math.max(0, Math.min(this.tiers.length - 1, Math.trunc(Number(tierIdx))));
    this.fixedTier = clamped;
    this.tierIndex = clamped;
    this.overBudgetStreak = 0;
    this.severeOverStreak = 0;
    this.underBudgetStreak = 0;
    this.cooldownTicks = 0;
    return this.currentTier;
  }

  suppressTooSlow() {
    this.tooSlowSuppressed = true;
    this.tooSlowTriggered = false;
    this.tooSlowStreak = 0;
  }

  _estimateTierCost(cur, target, curCostMs) {
    // Model tick wall time as fixed IPC/readback floor (~2.5 ms) + work proportional to substeps * iters
    const fixedFloor = Math.min(2.5, curCostMs * 0.35);
    const workPart = Math.max(0.5, curCostMs - fixedFloor);
    const ratio = this._tierWork(target) / Math.max(1, this._tierWork(cur));
    return fixedFloor + workPart * ratio;
  }

  /**
   * Observe one completed tick cost (wall ms and optional GPU timestamp ms).
   * Returns `{ changed: boolean, tier: object }`.
   */
  observeTick(costMs, gpuMs = null) {
    const cur = this.currentTier;
    const effMs = Math.max(0.1, gpuMs != null ? Math.max(costMs, gpuMs) : costMs);
    this.ticksObserved += 1;
    const alpha = this.ticksObserved <= this.warmupTicks ? 0.45 : 0.25;
    this.ewmaCostMs = this.ewmaCostMs * (1 - alpha) + effMs * alpha;

    if (this.fixedTier !== null) {
      return { changed: false, tier: cur };
    }
    if (this.cooldownTicks > 0) this.cooldownTicks -= 1;

    const periodMs = 1000 / cur.tickHz;
    // Allow brief GPU P-state boost + first-frame WebGL2 shader JIT warmup before downshifting
    if (this.ticksObserved <= this.warmupTicks) {
      return { changed: false, tier: cur };
    }

    if (effMs > periodMs * 1.22) {
      this.severeOverStreak += 1;
    } else {
      this.severeOverStreak = 0;
    }

    // Target <= 90% EWMA of tick period so 60 Hz tiers hold steady on normal desktop jitter
    if (this.ewmaCostMs > periodMs * 0.90 || effMs > periodMs * 1.12) {
      this.overBudgetStreak += 1;
      if (this.overBudgetStreak >= 3) this.underBudgetStreak = 0;
      else this.underBudgetStreak = Math.max(0, this.underBudgetStreak - 2);
      if ((this.severeOverStreak >= 3 || this.overBudgetStreak >= 6) && this.tierIndex < this.tiers.length - 1) {
        const oldIdx = this.tierIndex;
        this.tierIndex += 1;
        const next = this.currentTier;
        this.ewmaCostMs = this._estimateTierCost(cur, next, this.ewmaCostMs);
        this.overBudgetStreak = 0;
        this.severeOverStreak = 0;
        this.underBudgetStreak = 0;
        this.cooldownTicks = Math.round(next.tickHz * 3.0);
        this.transitions.push({ from: oldIdx, to: this.tierIndex, reason: "down", effMs });
        return { changed: true, tier: next };
      }
    } else {
      this.overBudgetStreak = 0;
      if (this.tierIndex > 0 && this.cooldownTicks === 0) {
        const faster = this.tiers[this.tierIndex - 1];
        const fasterPeriod = 1000 / faster.tickHz;
        const estFaster = this._estimateTierCost(cur, faster, this.ewmaCostMs);
        if (estFaster < fasterPeriod * 0.84 && this.ewmaCostMs < periodMs * 0.82) {
          this.underBudgetStreak += 1;
          if (this.underBudgetStreak >= Math.round(cur.tickHz * 2.0)) {
            const oldIdx = this.tierIndex;
            this.tierIndex -= 1;
            const next = this.currentTier;
            this.ewmaCostMs = estFaster;
            this.underBudgetStreak = 0;
            this.overBudgetStreak = 0;
            this.severeOverStreak = 0;
            this.cooldownTicks = Math.round(next.tickHz * 2.0);
            this.transitions.push({ from: oldIdx, to: this.tierIndex, reason: "up", effMs });
            return { changed: true, tier: next };
          }
        } else {
          this.underBudgetStreak = Math.max(0, this.underBudgetStreak - 2);
        }
      }
    }
    return { changed: false, tier: cur };
  }

  /**
   * Observe one ~1 s performance window. Never ends/kicks out the session;
   * tracks whether the solver is running in slow-motion fallback so the UI
   * can show a small quiet sign while staying playable.
   */
  observePerfWindow({ elapsedSec, realtimeRatio, ticksPerSec, timeScale = 1.0, pageHidden = false }) {
    if (pageHidden) return false;
    this.warmupSec += Math.max(0, elapsedSec);
    // Quiet slow-mo sign is tracked via `inAutoSlowMo` / `slowMoScale`; never kick out the player.
    this.tooSlowTriggered = false;
    this.tooSlowStreak = 0;
    return false;
  }
}

const SUPPORTED_TOOL_IDS = new Set(WEBGPU_TOOLS.map((t) => t.id));
const DEFAULT_UNLOCKED_TOOLS = Object.freeze([0, 1, 2, 7, 8, 9]);

// Buddy states (§2.9)
const STATE_IDLE = 0;
const STATE_FLINCH = 3;
const STATE_HELD = 7;
const STATE_AIRBORNE = 8;

const PLANE_PARTY_BASE = 0x10000000;
const SOFT_PARTY_BASE = 0x30000000;

// ---------------------------------------------------------------------------
// Wire Encoders / Decoders (§1.2, §2, §3)
// ---------------------------------------------------------------------------

export function encodeJsonFrame(msgType, payload, flags = 0) {
  const body = textEncoder.encode(JSON.stringify(payload));
  const buf = new ArrayBuffer(4 + body.byteLength);
  const dv = new DataView(buf);
  dv.setUint8(0, PROTOCOL_VERSION);
  dv.setUint8(1, msgType);
  dv.setUint16(2, flags, true);
  new Uint8Array(buf, 4).set(body);
  return buf;
}

export function encodeTopologyFrame({
  topoEpoch,
  restPos,
  tri,
  part = null,
  flags = 0,
  nBodies = 1,
}) {
  const nVerts = restPos.length / 3;
  const nTris = tri.length / 3;
  const triBytes = pad4(12 * nTris);
  const posBytes = pad4(12 * nVerts);
  const weldBytes = pad4(4 * nVerts);
  const pieceBytes = pad4(2 * nVerts);
  const bodyBytes = pad4(nVerts);
  const partBytes = pad4(nVerts);
  const matBytes = pad4(nTris);
  const total = 24 + triBytes + posBytes + weldBytes + pieceBytes + bodyBytes + partBytes + matBytes;

  const buf = new ArrayBuffer(total);
  const dv = new DataView(buf);
  dv.setUint8(0, PROTOCOL_VERSION);
  dv.setUint8(1, MSG.TOPOLOGY);
  dv.setUint16(2, flags, true);
  dv.setUint32(4, topoEpoch >>> 0, true);
  dv.setUint32(8, nVerts >>> 0, true);
  dv.setUint32(12, nTris >>> 0, true);
  dv.setUint32(16, nBodies >>> 0, true);
  dv.setUint32(20, 0, true);

  let off = 24;
  new Uint32Array(buf, off, tri.length).set(tri);
  off += triBytes;
  new Float32Array(buf, off, restPos.length).set(restPos);
  off += posBytes;
  const weld = new Uint32Array(buf, off, nVerts);
  for (let i = 0; i < nVerts; i++) weld[i] = i;
  off += weldBytes;
  // piece = 0 (u16[nVerts])
  off += pieceBytes;
  // body = 0 (u8[nVerts])
  off += bodyBytes;
  if (part) {
    new Uint8Array(buf, off, nVerts).set(part);
  }
  // tri_material = 0 (skin)
  return buf;
}

export function encodeVertexAttrFrame(topoEpoch, nVerts, attrs = null) {
  const total = 12 + pad4(4 * nVerts);
  const buf = new ArrayBuffer(total);
  const dv = new DataView(buf);
  dv.setUint8(0, PROTOCOL_VERSION);
  dv.setUint8(1, MSG.VERTEX_ATTR);
  dv.setUint16(2, 0, true);
  dv.setUint32(4, topoEpoch >>> 0, true);
  dv.setUint32(8, nVerts >>> 0, true);
  if (attrs) new Uint8Array(buf, 12, 4 * nVerts).set(attrs);
  return buf;
}

export function encodeSnapshotFrame({
  flags = 0,
  frame,
  topoEpoch,
  lastInputSeq,
  simTime,
  serverTime,
  timeScale = 1.0,
  frameMs = 0.0,
  gravity = [0, -9.81, 0],
  substeps = 5,
  bodies = [],
  pos,
  anchors = null,
  props = [],
  markers = [],
  events = [],
}) {
  const nVerts = pos.length / 3;
  const nBodies = bodies.length;
  const nAnchors = anchors ? anchors.length / 3 : 0;
  const nProps = props.length;
  const nMarkers = markers.length;
  const nEvents = events.length;

  const bodyBytes = pad4(nBodies * DEFAULT_RECORDS.body);
  const posBytes = pad4(12 * nVerts);
  const anchorBytes = pad4(12 * nAnchors);
  const propBytes = pad4(nProps * DEFAULT_RECORDS.prop);
  const markerBytes = pad4(nMarkers * DEFAULT_RECORDS.marker);
  const eventBytes = pad4(nEvents * DEFAULT_RECORDS.event);
  const total = 68 + bodyBytes + posBytes + anchorBytes + propBytes + markerBytes + eventBytes;

  const buf = new ArrayBuffer(total);
  const dv = new DataView(buf);
  dv.setUint8(0, PROTOCOL_VERSION);
  dv.setUint8(1, MSG.SNAPSHOT);
  dv.setUint16(2, flags & 0xffff, true);
  dv.setUint32(4, frame >>> 0, true);
  dv.setUint32(8, topoEpoch >>> 0, true);
  dv.setUint32(12, lastInputSeq >>> 0, true);
  dv.setFloat64(16, simTime, true);
  dv.setFloat64(24, serverTime, true);
  dv.setFloat32(32, timeScale, true);
  dv.setFloat32(36, frameMs, true);
  dv.setFloat32(40, gravity[0], true);
  dv.setFloat32(44, gravity[1], true);
  dv.setFloat32(48, gravity[2], true);
  dv.setUint32(52, nVerts >>> 0, true);
  dv.setUint16(56, nBodies & 0xffff, true);
  dv.setUint16(58, nAnchors & 0xffff, true);
  dv.setUint16(60, nProps & 0xffff, true);
  dv.setUint16(62, nMarkers & 0xffff, true);
  dv.setUint16(64, nEvents & 0xffff, true);
  dv.setUint16(66, substeps & 0xffff, true);

  let off = 68;
  for (let i = 0; i < nBodies; i++) {
    const b = bodies[i];
    dv.setUint8(off, (b.body ?? 0) & 0xff);
    dv.setUint8(off + 1, (b.state ?? 0) & 0xff);
    dv.setUint8(off + 2, (b.preset ?? 1) & 0xff);
    dv.setUint8(off + 3, (b.flags ?? 0) & 0xff);
    dv.setFloat32(off + 4, b.tear_progress ?? 0.0, true);
    dv.setFloat32(off + 8, b.core_speed ?? 0.0, true);
    dv.setUint16(off + 12, (b.n_pieces ?? 1) & 0xffff, true);
    dv.setUint16(off + 14, (b.core_piece ?? 0) & 0xffff, true);
    off += DEFAULT_RECORDS.body;
  }
  off = pad4(off);

  new Float32Array(buf, off, pos.length).set(pos);
  off += posBytes;

  if (nAnchors > 0) {
    new Float32Array(buf, off, anchors.length).set(anchors);
    off += anchorBytes;
  }

  for (let i = 0; i < nProps; i++) {
    const p = props[i];
    dv.setUint16(off, p.prop & 0xffff, true);
    dv.setUint8(off + 2, p.kind & 0xff);
    dv.setUint8(off + 3, p.flags & 0xff);
    dv.setFloat32(off + 4, p.pos[0], true);
    dv.setFloat32(off + 8, p.pos[1], true);
    dv.setFloat32(off + 12, p.pos[2], true);
    dv.setFloat32(off + 16, p.quat[0], true);
    dv.setFloat32(off + 20, p.quat[1], true);
    dv.setFloat32(off + 24, p.quat[2], true);
    dv.setFloat32(off + 28, p.quat[3], true);
    off += DEFAULT_RECORDS.prop;
  }
  off = pad4(off);

  for (let i = 0; i < nMarkers; i++) {
    const m = markers[i];
    dv.setUint16(off, (m.slot ?? i) & 0xffff, true);
    dv.setUint16(off + 2, m.kind & 0xffff, true);
    dv.setFloat32(off + 4, m.point[0], true);
    dv.setFloat32(off + 8, m.point[1], true);
    dv.setFloat32(off + 12, m.point[2], true);
    dv.setFloat32(off + 16, m.target[0], true);
    dv.setFloat32(off + 20, m.target[1], true);
    dv.setFloat32(off + 24, m.target[2], true);
    off += DEFAULT_RECORDS.marker;
  }
  off = pad4(off);

  for (let i = 0; i < nEvents; i++) {
    const e = events[i];
    dv.setUint8(off, e.type & 0xff);
    dv.setUint8(off + 1, (e.body ?? 0xff) & 0xff);
    dv.setUint16(off + 2, 0, true);
    dv.setUint32(off + 4, (e.a ?? 0) >>> 0, true);
    dv.setUint32(off + 8, (e.b ?? 0) >>> 0, true);
    dv.setFloat32(off + 12, e.pos[0], true);
    dv.setFloat32(off + 16, e.pos[1], true);
    dv.setFloat32(off + 20, e.pos[2], true);
    dv.setFloat32(off + 24, e.vec[0], true);
    dv.setFloat32(off + 28, e.vec[1], true);
    dv.setFloat32(off + 32, e.vec[2], true);
    dv.setFloat32(off + 36, e.magnitude ?? 0.0, true);
    dv.setFloat32(off + 40, e.param ?? 0.0, true);
    off += DEFAULT_RECORDS.event;
  }
  return buf;
}

/**
 * Decode and validate one client-to-server wire message (§1.1, §1.2, §3.1, §3.2).
 * Returns { ok: true, kind: "input"|"command"|"drop", ... } or { ok: false, closeCode }.
 */
export function decodeClientFrame(rawBuf) {
  let buf, byteOffset, byteLength;
  if (rawBuf instanceof ArrayBuffer) {
    buf = rawBuf; byteOffset = 0; byteLength = rawBuf.byteLength;
  } else if (ArrayBuffer.isView(rawBuf)) {
    buf = rawBuf.buffer; byteOffset = rawBuf.byteOffset; byteLength = rawBuf.byteLength;
  } else {
    return { ok: false, closeCode: CLOSE_CODE.LIMIT_OR_MALFORMED };
  }

  if (byteLength > MAX_CLIENT_MSG_BYTES || byteLength < 4) {
    return { ok: false, closeCode: CLOSE_CODE.LIMIT_OR_MALFORMED };
  }
  const dv = new DataView(buf, byteOffset, byteLength);
  const version = dv.getUint8(0);
  if (version !== PROTOCOL_VERSION) {
    return { ok: false, closeCode: CLOSE_CODE.VERSION };
  }
  const type = dv.getUint8(1);
  const flags = dv.getUint16(2, true);

  if (type === MSG.INPUT) {
    if (byteLength < MIN_INPUT_BYTES) {
      return { ok: false, closeCode: CLOSE_CODE.LIMIT_OR_MALFORMED };
    }
    const seq = dv.getUint32(4, true);
    const client_ms = dv.getUint32(8, true);
    const ray_origin = [dv.getFloat32(12, true), dv.getFloat32(16, true), dv.getFloat32(20, true)];
    const ray_dir = [dv.getFloat32(24, true), dv.getFloat32(28, true), dv.getFloat32(32, true)];
    const cam_forward = [dv.getFloat32(36, true), dv.getFloat32(40, true), dv.getFloat32(44, true)];
    const depth_offset = dv.getFloat32(48, true);
    const buttons = dv.getUint16(52, true);
    const modifiers = dv.getUint16(54, true);
    const tool = dv.getUint8(56);
    const view_frame = dv.getUint32(60, true);
    const pick_vertex = dv.getUint32(64, true);
    const pick_epoch = dv.getUint32(68, true);

    const floats = [...ray_origin, ...ray_dir, ...cam_forward, depth_offset];
    for (let i = 0; i < floats.length; i++) {
      if (!Number.isFinite(floats[i])) return { ok: true, kind: "drop" };
    }
    const rdLen = Math.hypot(ray_dir[0], ray_dir[1], ray_dir[2]);
    const cfLen = Math.hypot(cam_forward[0], cam_forward[1], cam_forward[2]);
    if (rdLen < 0.5 || cfLen < 0.5) return { ok: true, kind: "drop" };
    ray_dir[0] /= rdLen; ray_dir[1] /= rdLen; ray_dir[2] /= rdLen;
    cam_forward[0] /= cfLen; cam_forward[1] /= cfLen; cam_forward[2] /= cfLen;

    return {
      ok: true,
      kind: "input",
      flags,
      seq,
      client_ms,
      ray_origin,
      ray_dir,
      cam_forward,
      depth_offset: Math.max(-3.0, Math.min(3.0, depth_offset)),
      buttons,
      modifiers,
      tool,
      view_frame,
      pick_vertex,
      pick_epoch,
    };
  }

  if (type === MSG.COMMAND) {
    if (byteLength < 8) {
      return { ok: false, closeCode: CLOSE_CODE.LIMIT_OR_MALFORMED };
    }
    const jsonLen = byteLength - 8;
    if (jsonLen > MAX_COMMAND_JSON_BYTES) {
      return { ok: false, closeCode: CLOSE_CODE.LIMIT_OR_MALFORMED };
    }
    const seq = dv.getUint32(4, true);
    let payload;
    try {
      payload = JSON.parse(textDecoder.decode(new Uint8Array(buf, byteOffset + 8, jsonLen)));
    } catch {
      return { ok: false, closeCode: CLOSE_CODE.LIMIT_OR_MALFORMED };
    }
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
      return { ok: false, closeCode: CLOSE_CODE.LIMIT_OR_MALFORMED };
    }
    return { ok: true, kind: "command", flags, seq, payload };
  }

  return { ok: false, closeCode: CLOSE_CODE.LIMIT_OR_MALFORMED };
}

// ---------------------------------------------------------------------------
// Ray picking & drag-plane geometry (§3.1)
// ---------------------------------------------------------------------------

export function pickSurfaceTriangle(surfPos, surfTris, rayOrigin, rayDir, fallbackRadius = 0.075) {
  const ox = rayOrigin[0], oy = rayOrigin[1], oz = rayOrigin[2];
  const dx = rayDir[0], dy = rayDir[1], dz = rayDir[2];
  let bestT = Infinity;
  let bestVert = -1;
  let bestPt = null;
  const nTris = surfTris.length / 3;

  for (let f = 0; f < nTris; f++) {
    const i0 = surfTris[f * 3];
    const i1 = surfTris[f * 3 + 1];
    const i2 = surfTris[f * 3 + 2];
    const ax = surfPos[i0 * 3], ay = surfPos[i0 * 3 + 1], az = surfPos[i0 * 3 + 2];
    const e1x = surfPos[i1 * 3] - ax, e1y = surfPos[i1 * 3 + 1] - ay, e1z = surfPos[i1 * 3 + 2] - az;
    const e2x = surfPos[i2 * 3] - ax, e2y = surfPos[i2 * 3 + 1] - ay, e2z = surfPos[i2 * 3 + 2] - az;

    // Möller–Trumbore
    const hx = dy * e2z - dz * e2y;
    const hy = dz * e2x - dx * e2z;
    const hz = dx * e2y - dy * e2x;
    const a = e1x * hx + e1y * hy + e1z * hz;
    if (Math.abs(a) < 1e-8) continue;
    const invA = 1.0 / a;
    const sx = ox - ax, sy = oy - ay, sz = oz - az;
    const u = invA * (sx * hx + sy * hy + sz * hz);
    if (u < 0.0 || u > 1.0) continue;
    const qx = sy * e1z - sz * e1y;
    const qy = sz * e1x - sx * e1z;
    const qz = sx * e1y - sy * e1x;
    const v = invA * (dx * qx + dy * qy + dz * qz);
    if (v < 0.0 || u + v > 1.0) continue;
    const t = invA * (e2x * qx + e2y * qy + e2z * qz);
    if (t > 1e-4 && t < bestT) {
      bestT = t;
      const w = 1.0 - u - v;
      bestVert = w >= u && w >= v ? i0 : (u >= v ? i1 : i2);
      bestPt = [ox + t * dx, oy + t * dy, oz + t * dz];
    }
  }

  if (bestVert >= 0) return { surfVert: bestVert, point: bestPt, t: bestT };

  // Generous silhouette fallback: nearest surface vertex within fallbackRadius of the ray
  const nVerts = surfPos.length / 3;
  const r2Max = fallbackRadius * fallbackRadius;
  let bestD2 = r2Max;
  for (let i = 0; i < nVerts; i++) {
    const vx = surfPos[i * 3] - ox;
    const vy = surfPos[i * 3 + 1] - oy;
    const vz = surfPos[i * 3 + 2] - oz;
    const proj = vx * dx + vy * dy + vz * dz;
    if (proj <= 0.0) continue;
    const px = vx - proj * dx, py = vy - proj * dy, pz = vz - proj * dz;
    const d2 = px * px + py * py + pz * pz;
    if (d2 < bestD2) {
      bestD2 = d2;
      bestVert = i;
      bestT = proj;
      bestPt = [surfPos[i * 3], surfPos[i * 3 + 1], surfPos[i * 3 + 2]];
    }
  }
  return bestVert >= 0 ? { surfVert: bestVert, point: bestPt, t: bestT } : null;
}

export function intersectDragPlane(rayOrigin, rayDir, planePoint, planeNormal, depthOffset = 0.0) {
  const denom = rayDir[0] * planeNormal[0] + rayDir[1] * planeNormal[1] + rayDir[2] * planeNormal[2];
  if (Math.abs(denom) < 1e-6) return null;
  const px = planePoint[0] + depthOffset * planeNormal[0];
  const py = planePoint[1] + depthOffset * planeNormal[1];
  const pz = planePoint[2] + depthOffset * planeNormal[2];
  const t = ((px - rayOrigin[0]) * planeNormal[0] + (py - rayOrigin[1]) * planeNormal[1] + (pz - rayOrigin[2]) * planeNormal[2]) / denom;
  if (t <= 0.0) return null;
  return [
    rayOrigin[0] + t * rayDir[0],
    rayOrigin[1] + t * rayDir[1],
    rayOrigin[2] + t * rayDir[2],
  ];
}

function clampToRoom(pt, margin = 0.05) {
  return [
    Math.max(ROOM_MIN[0] + margin, Math.min(ROOM_MAX[0] - margin, pt[0])),
    Math.max(ROOM_MIN[1] + margin, Math.min(ROOM_MAX[1] - margin, pt[1])),
    Math.max(ROOM_MIN[2] + margin, Math.min(ROOM_MAX[2] - margin, pt[2])),
  ];
}

function percentile(xs, p) {
  if (!xs.length) return 0;
  const s = xs.slice().sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.floor(p * (s.length - 1) + 0.5))];
}

// ---------------------------------------------------------------------------
// Pure Protocol v1 Session (testable in Node with mock backend or on WebGPU)
// ---------------------------------------------------------------------------

export class WebGpuProtocolSession {
  /**
   * @param {object} backend - implements:
   *   {
   *     useF16, dt, substepsPerFrame, nVerts,
   *     surfVertMorton, surfTrisCompact, surfRestCompact, surfPartCompact,
   *     partNames, anchors, restMorton,
   *     setMaterial(presetId), setGravity(gY), setGrab(target, anchor),
   *     applyVelocityImpulse(mortonVert, dv, radius, speedCap),
   *     setPins(pinnedMortonSet),
   *     reset(dropHeight),
   *     step(substeps, iterations) -> Promise<{ posMorton, gpuMs, datMeta }>,
   *   }
   * @param {object} [opts]
   */
  constructor(backend, opts = {}) {
    this.backend = backend;
    this.build = opts.build || "webgpu-nedo-v1";
    this.iterations = opts.iterations ?? 10;
    this.speedCap = opts.speedCap ?? 8.5;
    this.impactMin = opts.impactMin ?? 0.02;
    this.grabStiffness = opts.grabStiffness ?? 1300.0; // critically damped mass-proportional omega^2 (s^-2)
    this.grabRadius = opts.grabRadius ?? 0.16;
    this.pokeSpeed = opts.pokeSpeed ?? 5.5;
    this.pokeRadius = opts.pokeRadius ?? 0.09;
    this.testCommands = Boolean(opts.testCommands);
    this.nowSec = opts.nowSec || (() => (typeof performance !== "undefined" ? performance.now() : Date.now()) / 1000);
    this.adaptTierId = opts.adaptTierId ?? 0;
    this.effectiveTickHz = opts.tickHz ?? 60;

    // Protocol state
    this.topoEpoch = 1;
    this.frame = 0;
    this.simTime = 0.0;
    this.lastInputSeq = 0;
    this.presetId = 1; // Gummy default
    this.toughness = 1.0;
    this.gravityMode = "normal";
    this.timeScale = 1.0;
    this.sandbox = false;
    this.debug = false;
    this.unlockedTools = Array.from(DEFAULT_UNLOCKED_TOOLS);
    this._unlocksRestored = false;
    this._substepAcc = 0.0;
    this._pendingDiscontinuity = true;
    this._sceneDirty = false;
    this._queued = [];
    this._prevButtons = 0;

    // Pick history ring buffer (>= 8 ticks per §3.1)
    this._pickHistory = [];
    this._latestSurfPos = new Float32Array(backend.surfRestCompact);
    this._latestMortonPos = new Float32Array(backend.restMorton);
    this._prevCom = [0, 0.25, 0];
    this._prevComVel = [0, 0, 0];
    this._flinchTicks = 0;

    // Interactive state
    this.grab = null; // { surfVert, mortonVert, planePoint, target, history: [{t, pt}] }
    this.pins = [];   // [{ slot, surfVert, mortonVert, point, kind }]
    this._nextPinSlot = 1;

    // Telemetry
    this._frameMsWindow = [];
    this._hitches = 0;
    this._lastStatsSec = -1e9;
    this._lastDatMeta = null;
  }

  setAdaptationTier(tier) {
    if (!tier) return;
    this.adaptTierId = tier.id;
    this.effectiveTickHz = tier.tickHz;
    this.iterations = tier.iterations;
    if (typeof this.backend.setStepConfig === "function") {
      this.backend.setStepConfig(tier.dt, tier.substeps, 1.0 / tier.tickHz, {
        minIters: tier.minIters ?? 0,
        adaptScaleTol: tier.adaptScaleTol ?? 0.0,
        adaptGradTol: tier.adaptGradTol ?? 0.0,
        predictorDatRounds: tier.predictorDatRounds ?? 5,
      });
    } else {
      this.backend.dt = tier.dt;
      this.backend.substepsPerFrame = tier.substeps;
    }
  }

  get gravityVec() {
    if (this.gravityMode === "flip") return [0.0, 9.81, 0.0];
    if (this.gravityMode === "zero") return [0.0, 0.0, 0.0];
    return [0.0, -9.81, 0.0];
  }

  get solverGravityScalar() {
    // In shaders.js: g.y += params.gravity * m (positive gravity pulls down -Y)
    if (this.gravityMode === "flip") return -9.81;
    if (this.gravityMode === "zero") return 0.0;
    return 9.81;
  }

  helloPayload() {
    const nSurf = this.backend.surfVertMorton.length;
    const nTris = this.backend.surfTrisCompact.length / 3;
    return {
      protocol: PROTOCOL_VERSION,
      game: "Squishy Studio",
      build: this.build,
      backend: this.backend.useF16 ? "webgpu-nedo-f16" : "webgpu-nedo-f32",
      backend_standin: false,
      backend_detail: this.backend.useF16 ? "WebGPU NeDO (FP16, DAT)" : "WebGPU NeDO (FP32, DAT)",
      tick_hz: 60,
      dt: this.backend.dt,
      substeps_per_frame: this.backend.substepsPerFrame,
      room: { min: Array.from(ROOM_MIN), max: Array.from(ROOM_MAX) },
      position_encoding: "f32",
      quant: { min: Array.from(DEFAULT_QUANT.min), max: Array.from(DEFAULT_QUANT.max) },
      records: { ...DEFAULT_RECORDS },
      tearing: "none",
      presets: WEBGPU_PRESETS.map((p) => ({ ...p })),
      default_preset: 1,
      tools: WEBGPU_TOOLS.map((t) => ({ ...t })),
      anchors: Array.from(ANCHOR_ORDER),
      limits: {
        max_verts: Math.max(4096, nSurf),
        max_tris: Math.max(8192, nTris),
        max_props: 32,
        max_pins: 16,
        max_bodies: 1,
      },
      speed_cap: this.speedCap,
      impact_min: this.impactMin,
      test_commands: this.testCommands,
    };
  }

  scenePayload() {
    return {
      settings: {
        preset: this.presetId,
        toughness: this.toughness,
        gravity_mode: this.gravityMode,
        time_scale: this.timeScale,
        sandbox: this.sandbox,
        debug: this.debug,
      },
      bodies: [{ id: 0, kind: "buddy", anchor_first: 0 }],
      parts: Array.from(this.backend.partNames || DEFAULT_PART_NAMES),
      props: [],
      unlocked_tools: this.unlockedTools.slice(),
      sticky_surfaces: [],
    };
  }

  buildConnectBurst(ready = true, detail = null) {
    const frames = [encodeJsonFrame(MSG.HELLO, this.helloPayload())];
    if (!ready) {
      frames.push(encodeJsonFrame(MSG.STATUS, {
        phase: "loading",
        progress: 0.1,
        detail: detail || "Initializing WebGPU NeDO solver",
      }));
      return frames;
    }
    frames.push(...this.buildReadyBurst(detail));
    return frames;
  }

  buildReadyBurst(detail = null) {
    const nSurf = this.backend.surfVertMorton.length;
    return [
      encodeJsonFrame(MSG.STATUS, {
        phase: "ready",
        progress: 1.0,
        detail: detail || (this.backend.useF16 ? "Ready (WebGPU NeDO FP16)" : "Ready (WebGPU NeDO FP32)"),
      }),
      encodeJsonFrame(MSG.SCENE, this.scenePayload()),
      encodeTopologyFrame({
        topoEpoch: this.topoEpoch,
        restPos: this.backend.surfRestCompact,
        tri: this.backend.surfTrisCompact,
        part: this.backend.surfPartCompact,
        flags: TOPO_FLAG.RESYNC,
        nBodies: 1,
      }),
      encodeVertexAttrFrame(this.topoEpoch, nSurf),
    ];
  }

  onDisconnect() {
    this._prevButtons = 0;
    this._queued.length = 0;
    if (this.grab) {
      this.grab = null;
      this.backend.setGrab([0, 0, 0, 0], [0, 0, 0, 0]);
    }
  }

  /**
   * Queue one raw client-to-server wire frame.
   * Returns { closeCode: number | null }.
   */
  enqueueRaw(rawBuf) {
    const dec = decodeClientFrame(rawBuf);
    if (!dec.ok) return { closeCode: dec.closeCode };
    if (dec.kind === "drop") return { closeCode: null };
    this._queued.push(dec);
    return { closeCode: null };
  }

  _getSurfPosForFrame(viewFrame) {
    for (let i = this._pickHistory.length - 1; i >= 0; i--) {
      if (this._pickHistory[i].frame === viewFrame) return this._pickHistory[i].surfPos;
    }
    return this._latestSurfPos;
  }

  async _syncPinsToBackend() {
    const pinSet = new Set();
    for (const p of this.pins) pinSet.add(p.mortonVert);
    await this.backend.setPins(pinSet);
  }

  async _applyInput(inp) {
    this.lastInputSeq = Math.max(this.lastInputSeq, inp.seq);
    const prev = this._prevButtons;
    const cur = inp.buttons;
    this._prevButtons = cur;

    const actPressed = (cur & BTN.ACT) !== 0 && (prev & BTN.ACT) === 0;
    const actHeld = (cur & BTN.ACT) !== 0;
    const actReleased = (cur & BTN.ACT) === 0 && (prev & BTN.ACT) !== 0;
    const cancelPressed = (cur & BTN.CANCEL) !== 0 && (prev & BTN.CANCEL) === 0;

    if (cancelPressed && this.grab) {
      this.grab = null;
      this.backend.setGrab([0, 0, 0, 0], [0, 0, 0, 0]);
      return;
    }

    const toolUnlocked = this.unlockedTools.includes(inp.tool);
    if (!toolUnlocked && actPressed) return;

    // Pick helper
    const doPick = () => {
      const surfPos = this._getSurfPosForFrame(inp.view_frame);
      const nSurf = this.backend.surfVertMorton.length;
      if (inp.pick_vertex !== 0xffffffff && inp.pick_epoch === this.topoEpoch && inp.pick_vertex < nSurf) {
        const sv = inp.pick_vertex;
        return {
          surfVert: sv,
          point: [surfPos[sv * 3], surfPos[sv * 3 + 1], surfPos[sv * 3 + 2]],
        };
      }
      return pickSurfaceTriangle(surfPos, this.backend.surfTrisCompact, inp.ray_origin, inp.ray_dir);
    };

    if (inp.tool === 0) {
      // Grab & Throw
      const sampleT = Number.isFinite(inp.client_ms) && inp.client_ms > 0 ? inp.client_ms * 0.001 : this.simTime;
      if (actPressed) {
        const hit = doPick();
        if (hit) {
          const mv = this.backend.surfVertMorton[hit.surfVert];
          const clamped = clampToRoom(hit.point, 0.03);
          this.grab = {
            surfVert: hit.surfVert,
            mortonVert: mv,
            planePoint: hit.point.slice(),
            target: clamped,
            history: [{ t: sampleT, simT: this.simTime, pt: clamped }],
          };
          const invTwoR2 = 1.0 / (2.0 * this.grabRadius * this.grabRadius);
          this.backend.setGrab(
            [clamped[0], clamped[1], clamped[2], this.grabStiffness],
            [hit.point[0], hit.point[1], hit.point[2], invTwoR2]
          );
        }
      }
      if (actHeld && this.grab) {
        const hitPt = intersectDragPlane(
          inp.ray_origin, inp.ray_dir, this.grab.planePoint, inp.cam_forward, inp.depth_offset
        );
        if (hitPt) {
          const clamped = clampToRoom(hitPt, 0.03);
          this.grab.target = clamped;
          this.grab.history.push({ t: sampleT, simT: this.simTime, pt: clamped });
          while (this.grab.history.length > 8) this.grab.history.shift();
        }
      }
      if (actReleased && this.grab) {
        const g = this.grab;
        // Include the release packet's own ray (which carries touch flick lead from input.js!)
        const relHit = intersectDragPlane(
          inp.ray_origin, inp.ray_dir, g.planePoint, inp.cam_forward, inp.depth_offset
        );
        if (relHit) {
          const clampedRel = clampToRoom(relHit, 0.03);
          g.target = clampedRel;
          g.history.push({ t: sampleT, simT: this.simTime, pt: clampedRel });
          while (g.history.length > 8) g.history.shift();
        }
        this.grab = null;
        this.backend.setGrab([0, 0, 0, 0], [0, 0, 0, 0]);
        if ((inp.modifiers & MOD.SHIFT) !== 0) {
          // Leave an anchor pin at the grabbed vertex (§3.1)
          if (this.pins.length < 16) {
            this.pins.push({
              slot: this._nextPinSlot++,
              surfVert: g.surfVert,
              mortonVert: g.mortonVert,
              point: g.target.slice(),
              kind: MARKER_KIND.ANCHOR,
            });
            await this._syncPinsToBackend();
          }
        } else if (g.history.length >= 2) {
          // Compute release velocity over recent ~85 ms of client time (falling back to sim time), capped at speedCap (§3.1)
          const last = g.history[g.history.length - 1];
          let first = g.history[0];
          for (let k = g.history.length - 2; k >= 0; k--) {
            first = g.history[k];
            if (last.t - first.t >= 0.085) break;
          }
          const dtClient = last.t - first.t;
          const dtSim = last.simT - first.simT;
          const dtHist = Math.max(1 / 60, dtClient > 0.004 ? dtClient : dtSim);
          let vx = (last.pt[0] - first.pt[0]) / dtHist;
          let vy = (last.pt[1] - first.pt[1]) / dtHist;
          let vz = (last.pt[2] - first.pt[2]) / dtHist;
          const spd = Math.hypot(vx, vy, vz);
          if (spd > 0.25) {
            const capSpd = Math.min(spd, this.speedCap);
            const scale = (capSpd / spd) * 0.85;
            await this.backend.applyVelocityImpulse(
              g.mortonVert,
              [vx * scale, vy * scale, vz * scale],
              0.30,
              this.speedCap
            );
          }
        }
      }
    } else if (inp.tool === 1) {
      // Poke: sharp capped impulse along ray_dir
      if (actPressed) {
        const hit = doPick();
        if (hit) {
          const mv = this.backend.surfVertMorton[hit.surfVert];
          const dv = [
            inp.ray_dir[0] * this.pokeSpeed,
            inp.ray_dir[1] * this.pokeSpeed,
            inp.ray_dir[2] * this.pokeSpeed,
          ];
          await this.backend.applyVelocityImpulse(mv, dv, this.pokeRadius, this.speedCap);
        }
      }
    } else if (inp.tool === 2) {
      // Pin: toggle pin at hit vertex
      if (actPressed) {
        const hit = doPick();
        if (hit) {
          const mv = this.backend.surfVertMorton[hit.surfVert];
          const existingIdx = this.pins.findIndex((p) => {
            const dx = p.point[0] - hit.point[0];
            const dy = p.point[1] - hit.point[1];
            const dz = p.point[2] - hit.point[2];
            return p.surfVert === hit.surfVert || (dx * dx + dy * dy + dz * dz) < 0.06 * 0.06;
          });
          if (existingIdx >= 0) {
            this.pins.splice(existingIdx, 1);
          } else if (this.pins.length < 16) {
            this.pins.push({
              slot: this._nextPinSlot++,
              surfVert: hit.surfVert,
              mortonVert: mv,
              point: hit.point.slice(),
              kind: MARKER_KIND.PIN,
            });
          }
          await this._syncPinsToBackend();
        }
      }
    }
  }

  async _applyCommand(cmdMsg, nextFrame, reliableFrames) {
    this.lastInputSeq = Math.max(this.lastInputSeq, cmdMsg.seq);
    const p = cmdMsg.payload;
    const name = typeof p.cmd === "string" ? p.cmd : "";
    const reply = (ok, error = undefined, result = {}) => {
      const obj = { seq: cmdMsg.seq, ok, frame: nextFrame, result };
      if (!ok && error) obj.error = error;
      reliableFrames.push(encodeJsonFrame(MSG.REPLY, obj));
    };

    if (name.startsWith("test_") && !this.testCommands) {
      reply(false, "test_off");
      return;
    }

    switch (name) {
      case "set_preset": {
        const id = Number(p.preset);
        if (!Number.isInteger(id) || id < 0 || id >= MATERIAL_PRESETS_BY_ID.length) {
          reply(false, "range");
          return;
        }
        this.presetId = id;
        this.backend.setMaterial(id);
        this._sceneDirty = true;
        reply(true, undefined, { preset: id });
        return;
      }
      case "set_toughness": {
        const v = Number(p.value);
        if (!Number.isFinite(v) || v < 0.7 || v > 1.2) {
          reply(false, "range");
          return;
        }
        this.toughness = v;
        this._sceneDirty = true;
        reply(true, undefined, { toughness: v });
        return;
      }
      case "set_gravity": {
        const mode = p.mode;
        if (mode !== "normal" && mode !== "flip" && mode !== "zero") {
          reply(false, "range");
          return;
        }
        if (mode === "flip" && !this.unlockedTools.includes(7)) {
          reply(false, "locked");
          return;
        }
        if (mode === "zero" && !this.unlockedTools.includes(8)) {
          reply(false, "locked");
          return;
        }
        this.gravityMode = mode;
        this.backend.setGravity(this.solverGravityScalar);
        this._sceneDirty = true;
        reply(true, undefined, { gravity_mode: mode });
        return;
      }
      case "set_time_scale": {
        const v = Number(p.value);
        if (!Number.isFinite(v) || v < 0.1 || v > 1.0) {
          reply(false, "range");
          return;
        }
        if (v < 1.0 && !this.unlockedTools.includes(9)) {
          reply(false, "locked");
          return;
        }
        this.timeScale = v;
        this._sceneDirty = true;
        reply(true, undefined, { time_scale: v });
        return;
      }
      case "reset": {
        this.grab = null;
        this.pins = [];
        this.backend.setGrab([0, 0, 0, 0], [0, 0, 0, 0]);
        await this.backend.reset(typeof p.height === "number" ? Math.max(0.0, Math.min(1.0, p.height)) : 0.25);
        this._pendingDiscontinuity = true;
        this._sceneDirty = true;
        reply(true);
        return;
      }
      case "heal":
      case "clear_props":
      case "clear_tools": {
        reply(true);
        return;
      }
      case "clear_pins": {
        this.pins = [];
        await this._syncPinsToBackend();
        this._sceneDirty = true;
        reply(true);
        return;
      }
      case "set_sandbox": {
        this.sandbox = Boolean(p.on);
        if (this.sandbox) this.unlockedTools = Array.from(SUPPORTED_TOOL_IDS);
        this._sceneDirty = true;
        reply(true, undefined, { sandbox: this.sandbox });
        return;
      }
      case "restore_unlocks": {
        if (!this._unlocksRestored && Array.isArray(p.tools)) {
          this._unlocksRestored = true;
          const merged = new Set(this.unlockedTools);
          for (const id of p.tools) {
            if (SUPPORTED_TOOL_IDS.has(id)) merged.add(id);
          }
          this.unlockedTools = Array.from(merged).sort((a, b) => a - b);
          this._sceneDirty = true;
        }
        reply(true, undefined, { unlocked_tools: this.unlockedTools.slice() });
        return;
      }
      case "set_debug": {
        this.debug = Boolean(p.on);
        this._sceneDirty = true;
        reply(true, undefined, { debug: this.debug });
        return;
      }
      case "resync": {
        const nSurf = this.backend.surfVertMorton.length;
        reliableFrames.push(
          encodeJsonFrame(MSG.SCENE, this.scenePayload()),
          encodeTopologyFrame({
            topoEpoch: this.topoEpoch,
            restPos: this.backend.surfRestCompact,
            tri: this.backend.surfTrisCompact,
            part: this.backend.surfPartCompact,
            flags: TOPO_FLAG.RESYNC,
            nBodies: 1,
          }),
          encodeVertexAttrFrame(this.topoEpoch, nSurf)
        );
        this._sceneDirty = false;
        reply(true);
        return;
      }
      case "client_stats": {
        reply(true);
        return;
      }
      case "second_body": {
        reply(false, "locked");
        return;
      }
      default: {
        reply(false, "unknown");
        return;
      }
    }
  }

  _extractSurfaceAndAnchors(posMorton) {
    const svm = this.backend.surfVertMorton;
    const nSurf = svm.length;
    const surfPos = new Float32Array(nSurf * 3);
    for (let i = 0; i < nSurf; i++) {
      const m = svm[i];
      surfPos[i * 3] = posMorton[m * 3];
      surfPos[i * 3 + 1] = posMorton[m * 3 + 1];
      surfPos[i * 3 + 2] = posMorton[m * 3 + 2];
    }

    const anchorDefs = this.backend.anchors || [];
    const anchors = new Float32Array(anchorDefs.length * 3);
    for (let a = 0; a < anchorDefs.length; a++) {
      const def = anchorDefs[a];
      const vm = def.verts_morton;
      const bw = def.bary;
      let ax = 0, ay = 0, az = 0;
      for (let c = 0; c < 4; c++) {
        const idx = vm[c] * 3;
        ax += bw[c] * posMorton[idx];
        ay += bw[c] * posMorton[idx + 1];
        az += bw[c] * posMorton[idx + 2];
      }
      anchors[a * 3] = ax;
      anchors[a * 3 + 1] = ay;
      anchors[a * 3 + 2] = az;
    }
    return { surfPos, anchors };
  }

  /**
   * Execute one simulation tick: drain queued INPUT & COMMAND in seq order,
   * step the physics backend, build reliable frames (REPLY, SCENE, STATS) + SNAPSHOT.
   * Returns Array<ArrayBuffer> in strict §1.4 rule 1 wire order.
   */
  async tick() {
    const t0Sec = this.nowSec();
    const nextFrame = this.frame + 1;
    const reliableFrames = [];

    // 1. Drain all queued INPUT and COMMAND in arrival/seq order before stepping
    const batch = this._queued.splice(0, this._queued.length);
    for (let i = 0; i < batch.length; i++) {
      const item = batch[i];
      if (item.kind === "input") {
        await this._applyInput(item);
      } else if (item.kind === "command") {
        await this._applyCommand(item, nextFrame, reliableFrames);
      }
    }

    // 2. Keep active grab anchor locked onto the live world position of the grabbed vertex
    if (this.grab) {
      const mv = this.grab.mortonVert;
      const gx = this._latestMortonPos[mv * 3];
      const gy = this._latestMortonPos[mv * 3 + 1];
      const gz = this._latestMortonPos[mv * 3 + 2];
      const invTwoR2 = 1.0 / (2.0 * this.grabRadius * this.grabRadius);
      this.backend.setGrab(
        [this.grab.target[0], this.grab.target[1], this.grab.target[2], this.grabStiffness],
        [gx, gy, gz, invTwoR2]
      );
    }

    // 3. Substep accumulator (§1.4)
    this._substepAcc += this.timeScale * this.backend.substepsPerFrame;
    const substeps = Math.floor(this._substepAcc + 1e-9);
    this._substepAcc -= substeps;

    // 4. Advance physics
    const stepRes = await this.backend.step(substeps, this.iterations);
    const posMorton = stepRes.posMorton;
    this._latestMortonPos = posMorton;
    if (stepRes.datMeta) this._lastDatMeta = stepRes.datMeta;

    const { surfPos, anchors } = this._extractSurfaceAndAnchors(posMorton);
    this._latestSurfPos = surfPos;

    this.frame = nextFrame;
    const tickDt = substeps * this.backend.dt;
    this.simTime += tickDt;

    // Record pick history (keep 16 ticks)
    this._pickHistory.push({ frame: this.frame, surfPos });
    if (this._pickHistory.length > 16) this._pickHistory.shift();

    // 5. Compute body metrics + wall/floor impact events for sound, face & mind
    const nSurf = surfPos.length / 3;
    let cx = 0, cy = 0, cz = 0;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, minZ = Infinity, maxZ = -Infinity;
    for (let i = 0; i < nSurf; i++) {
      const x = surfPos[i * 3], y = surfPos[i * 3 + 1], z = surfPos[i * 3 + 2];
      cx += x; cy += y; cz += z;
      if (x < minX) minX = x; if (x > maxX) maxX = x;
      if (y < minY) minY = y; if (y > maxY) maxY = y;
      if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
    }
    cx /= nSurf; cy /= nSurf; cz /= nSurf;
    const invTickDt = tickDt > 0 ? 1.0 / tickDt : 0.0;
    const comVel = this._pendingDiscontinuity
      ? [0, 0, 0]
      : [(cx - this._prevCom[0]) * invTickDt, (cy - this._prevCom[1]) * invTickDt, (cz - this._prevCom[2]) * invTickDt];
    const coreSpeed = Math.hypot(comVel[0], comVel[1], comVel[2]);

    const events = [];
    if (!this._pendingDiscontinuity && tickDt > 0) {
      const dvx = comVel[0] - this._prevComVel[0];
      const dvy = comVel[1] - this._prevComVel[1];
      const dvz = comVel[2] - this._prevComVel[2];
      const massKg = 5.76;
      // Check room plane impacts (plane ids §2.9: 0 floor, 1 ceil, 2 -x, 3 +x, 4 -z, 5 +z)
      const planes = [
        { id: 0, touching: minY <= ROOM_MIN[1] + 0.008, dvN: dvy, vRel: -this._prevComVel[1], n: [0, 1, 0], pt: [cx, ROOM_MIN[1], cz] },
        { id: 1, touching: maxY >= ROOM_MAX[1] - 0.008, dvN: -dvy, vRel: this._prevComVel[1], n: [0, -1, 0], pt: [cx, ROOM_MAX[1], cz] },
        { id: 2, touching: minX <= ROOM_MIN[0] + 0.008, dvN: dvx, vRel: -this._prevComVel[0], n: [1, 0, 0], pt: [ROOM_MIN[0], cy, cz] },
        { id: 3, touching: maxX >= ROOM_MAX[0] - 0.008, dvN: -dvx, vRel: this._prevComVel[0], n: [-1, 0, 0], pt: [ROOM_MAX[0], cy, cz] },
        { id: 4, touching: minZ <= ROOM_MIN[2] + 0.008, dvN: dvz, vRel: -this._prevComVel[2], n: [0, 0, 1], pt: [cx, cy, ROOM_MIN[2]] },
        { id: 5, touching: maxZ >= ROOM_MAX[2] - 0.008, dvN: -dvz, vRel: this._prevComVel[2], n: [0, 0, -1], pt: [cx, cy, ROOM_MAX[2]] },
      ];
      for (const pl of planes) {
        if (pl.touching && pl.dvN > 0.35 && pl.vRel > 0.3) {
          const impulse = massKg * pl.dvN * 0.45;
          if (impulse >= this.impactMin) {
            events.push({
              type: EVENT_TYPE.IMPACT,
              body: 0,
              a: SOFT_PARTY_BASE,
              b: PLANE_PARTY_BASE | pl.id,
              pos: pl.pt,
              vec: pl.n,
              magnitude: impulse,
              param: Math.max(pl.vRel, pl.dvN),
            });
            if (pl.vRel > 1.8) this._flinchTicks = 18;
          }
        }
      }
    }
    this._prevCom = [cx, cy, cz];
    this._prevComVel = comVel;
    if (this._flinchTicks > 0) this._flinchTicks -= 1;

    const touchingFloor = minY <= ROOM_MIN[1] + 0.015;
    let bodyFlags = 0;
    if (this.grab) bodyFlags |= BODY_FLAG.GRABBED;
    if (touchingFloor) bodyFlags |= BODY_FLAG.SUPPORT;
    let bodyState = STATE_IDLE;
    if (this.grab) bodyState = STATE_HELD;
    else if (this._flinchTicks > 0) bodyState = STATE_FLINCH;
    else if (!touchingFloor) bodyState = STATE_AIRBORNE;

    const markers = [];
    if (this.grab) {
      const mv = this.grab.mortonVert;
      markers.push({
        slot: 0,
        kind: MARKER_KIND.GRAB,
        point: [posMorton[mv * 3], posMorton[mv * 3 + 1], posMorton[mv * 3 + 2]],
        target: this.grab.target.slice(),
      });
    }
    for (const pin of this.pins) {
      const mv = pin.mortonVert;
      const pt = [posMorton[mv * 3], posMorton[mv * 3 + 1], posMorton[mv * 3 + 2]];
      markers.push({ slot: pin.slot, kind: pin.kind, point: pt, target: pt });
    }

    const nowSec = this.nowSec();
    const frameMs = stepRes.gpuMs != null ? stepRes.gpuMs : (nowSec - t0Sec) * 1000.0;
    this._frameMsWindow.push(frameMs);
    if (this._frameMsWindow.length > 300) this._frameMsWindow.shift();
    if (frameMs > 25.0) this._hitches += 1;

    if (this._sceneDirty) {
      reliableFrames.push(encodeJsonFrame(MSG.SCENE, this.scenePayload()));
      this._sceneDirty = false;
    }

    if (this.debug && nowSec - this._lastStatsSec >= 0.25) {
      this._lastStatsSec = nowSec;
      const dm = this._lastDatMeta;
      reliableFrames.push(encodeJsonFrame(MSG.STATS, {
        frame_ms_p50: Math.round(percentile(this._frameMsWindow, 0.5) * 100) / 100,
        frame_ms_p99: Math.round(percentile(this._frameMsWindow, 0.99) * 100) / 100,
        hitches: this._hitches,
        rollbacks: 0,
        rollback_causes: {},
        i_self: 0,
        k_iters: this.iterations,
        k_burst_ticks: 0,
        n_pieces: 1,
        contact_pairs: dm ? (dm.vtCount + dm.eeCount) : 0,
        dat_refreshes: dm ? dm.totalRefreshes : 0,
        overflows: dm ? dm.overflowEvents : 0,
        grace_pairs: 0,
        gpu_mem_mb: 0,
        host_rss_mb: 0,
        metrics_ms: 0,
      }));
    }

    let snapFlags = 0;
    if (this._pendingDiscontinuity) {
      snapFlags |= SNAP_FLAG.DISCONTINUITY;
      this._pendingDiscontinuity = false;
    }
    if (frameMs > 25.0) snapFlags |= SNAP_FLAG.HITCH;

    const snap = encodeSnapshotFrame({
      flags: snapFlags,
      frame: this.frame,
      topoEpoch: this.topoEpoch,
      lastInputSeq: this.lastInputSeq,
      simTime: this.simTime,
      serverTime: nowSec,
      timeScale: this.timeScale,
      frameMs,
      gravity: this.gravityVec,
      substeps,
      bodies: [{
        body: 0,
        state: bodyState,
        preset: this.presetId,
        flags: bodyFlags,
        tear_progress: 0.0,
        core_speed: coreSpeed,
        n_pieces: 1,
        core_piece: 0,
      }],
      pos: surfPos,
      anchors,
      props: [],
      markers,
      events,
    });

    reliableFrames.push(snap);
    return reliableFrames;
  }
}

// ---------------------------------------------------------------------------
// Real WebGPU Solver Backend Adapter
// ---------------------------------------------------------------------------

function sliceMeshArray(buf, info) {
  if (info.dtype === "uint32") return new Uint32Array(buf, info.byteOffset, info.byteLength / 4);
  if (info.dtype === "uint8") return new Uint8Array(buf, info.byteOffset, info.byteLength);
  return new Float32Array(buf, info.byteOffset, info.byteLength / 4);
}

export class WebGpuSolverBackend {
  constructor(solver, meshMeta, meshBin, substepsPerFrame = 5) {
    this.solver = solver;
    this.useF16 = solver.useF16;
    this.dt = solver.config.dt;
    this.substepsPerFrame = substepsPerFrame;
    this.nVerts = solver.nVerts;
    this.restMorton = solver.restMorton;
    this.partNames = meshMeta.part_names || Array.from(DEFAULT_PART_NAMES);
    this.anchors = meshMeta.anchors || [];

    const a = meshMeta.arrays;
    if (a.surf_vert_morton && a.surf_tris_compact && a.surf_rest_compact && a.surf_part_compact) {
      this.surfVertMorton = new Uint32Array(sliceMeshArray(meshBin, a.surf_vert_morton));
      this.surfTrisCompact = new Uint32Array(sliceMeshArray(meshBin, a.surf_tris_compact));
      this.surfRestCompact = new Float32Array(sliceMeshArray(meshBin, a.surf_rest_compact));
      this.surfPartCompact = new Uint8Array(sliceMeshArray(meshBin, a.surf_part_compact));
    } else {
      // Fallback for older mesh bundles without compact surface arrays
      this.surfVertMorton = new Uint32Array(this.nVerts);
      for (let i = 0; i < this.nVerts; i++) this.surfVertMorton[i] = i;
      this.surfTrisCompact = new Uint32Array(solver.facesMorton);
      this.surfRestCompact = new Float32Array(solver.restMorton);
      this.surfPartCompact = new Uint8Array(this.nVerts);
    }
    this._restMinY = Infinity;
    for (let i = 0; i < this.nVerts; i++) {
      this._restMinY = Math.min(this._restMinY, this.restMorton[i * 3 + 1]);
    }
    this._lastPosMorton = null;
    this._lastDatMeta = null;
  }

  setStepConfig(dt, substepsPerFrame, frameDt, adaptIterOpts = null) {
    this.dt = dt;
    this.substepsPerFrame = substepsPerFrame;
    const cfg = { dt, frameDt };
    if (adaptIterOpts) {
      cfg.minIters = adaptIterOpts.minIters ?? 0;
      cfg.adaptScaleTol = adaptIterOpts.adaptScaleTol ?? 0.0;
      cfg.adaptGradTol = adaptIterOpts.adaptGradTol ?? 0.0;
      if (adaptIterOpts.predictorDatRounds != null) {
        cfg.predictorDatRounds = adaptIterOpts.predictorDatRounds;
      }
    }
    this.solver.setConfig(cfg);
  }

  setMaterial(presetId) {
    this.solver.setMaterial(presetId);
  }

  setGravity(gY) {
    this.solver.setConfig({ gravity: gY });
  }

  setGrab(target, anchor) {
    this.solver.setConfig({ grabTarget: target, grabAnchor: anchor });
  }

  async applyVelocityImpulse(mortonVert, dv, radius, speedCap) {
    const rx = this.restMorton[mortonVert * 3];
    const ry = this.restMorton[mortonVert * 3 + 1];
    const rz = this.restMorton[mortonVert * 3 + 2];
    const invTwoR2 = 1.0 / (2.0 * radius * radius);
    const dvArr = new Float32Array(this.nVerts * 3);
    for (let i = 0; i < this.nVerts; i++) {
      const dx = this.restMorton[i * 3] - rx;
      const dy = this.restMorton[i * 3 + 1] - ry;
      const dz = this.restMorton[i * 3 + 2] - rz;
      const w = Math.exp(-(dx * dx + dy * dy + dz * dz) * invTwoR2);
      if (w > 1e-3) {
        dvArr[i * 3] = dv[0] * w;
        dvArr[i * 3 + 1] = dv[1] * w;
        dvArr[i * 3 + 2] = dv[2] * w;
      }
    }
    await this.solver.applyVelocityImpulseMorton(dvArr, speedCap);
  }

  async setPins(pinnedMortonSet) {
    const mask = new Uint8Array(this.nVerts);
    for (const mv of pinnedMortonSet) {
      if (mv < this.nVerts) mask[mv] = 1;
    }
    await this.solver.updatePinnedMorton(mask);
  }

  async reset(dropHeight = 0.25) {
    const n = this.nVerts;
    const pos = new Float32Array(n * 3);
    const vel = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      pos[i * 3] = this.restMorton[i * 3];
      pos[i * 3 + 1] = this.restMorton[i * 3 + 1] - this._restMinY + dropHeight;
      pos[i * 3 + 2] = this.restMorton[i * 3 + 2];
    }
    this.solver.setStateMorton(pos, vel);
    this._lastPosMorton = pos;
    this._lastDatMeta = await this.solver.forceDetect();
  }

  async step(substeps, iterations) {
    if (substeps <= 0) {
      if (!this._lastPosMorton) this._lastPosMorton = await this.solver.readPositionsMorton();
      if (!this._lastDatMeta) this._lastDatMeta = await this.solver.readDatMeta();
      return { posMorton: this._lastPosMorton, gpuMs: 0, datMeta: this._lastDatMeta };
    }
    const res = await this.solver.stepSubsteps(substeps, iterations, { sync: true, readPositions: true });
    this._lastPosMorton = res?.positions || await this.solver.readPositionsMorton();
    this._lastDatMeta = res?.datMeta || await this.solver.readDatMeta();
    return { posMorton: this._lastPosMorton, gpuMs: res?.gpuMs ?? null, datMeta: this._lastDatMeta };
  }
}

// Zero-delay macrotask yield so incoming INPUT/COMMAND postMessages are drained without
// incurring browser setTimeout(1) clamping (1.5–4 ms).
function makeYielder() {
  if (typeof MessageChannel === "function") {
    const ch = new MessageChannel();
    const queue = [];
    ch.port1.onmessage = () => {
      const fn = queue.shift();
      if (fn) fn();
    };
    return () => new Promise((resolve) => {
      queue.push(resolve);
      ch.port2.postMessage(null);
    });
  }
  return () => new Promise((resolve) => setTimeout(resolve, 0));
}

// ---------------------------------------------------------------------------
// MessagePort-compatible WebGpuPort (for LocalHub in-page or headless tests)
// ---------------------------------------------------------------------------

export class WebGpuPort extends EventTarget {
  /**
   * @param {object} [opts]
   * @param {string} [opts.bundleBaseUrl]
   * @param {number} [opts.substeps]
   * @param {number} [opts.iterations]
   * @param {number} [opts.queryRadius]
   * @param {boolean} [opts.forceFp32] - disable shader-f16 even if adapter supports it
   * @param {boolean} [opts.enableRigidRef] - GPU rigid Kabsch pre-move (default true)
   * @param {number} [opts.gpuWorkMultiplier] - honest slow-GPU test switch (default 1.0)
   * @param {number|null} [opts.fixedTier] - lock adaptation tier for testing (default null = auto)
   * @param {number} [opts.maxSubstepsPerSubmit] - GPU preemption granularity (default 1 for smooth 60 fps render)
   * @param {number} [opts.dropHeight]
   */
  constructor(opts = {}) {
    super();
    this.bundleBaseUrl = (opts.bundleBaseUrl || "./webgpu/").replace(/\/?$/, "/");
    this.substeps = opts.substeps ?? 5;
    this.iterations = opts.iterations ?? 10;
    this.queryRadius = opts.queryRadius ?? 0.016;
    this.forceFp32 = Boolean(opts.forceFp32);
    this.enableRigidRef = opts.enableRigidRef !== false;
    this.gpuWorkMultiplier = Math.max(1.0, Number(opts.gpuWorkMultiplier) || 1.0);
    this.maxSubstepsPerSubmit = opts.maxSubstepsPerSubmit ?? 1;
    this.dropHeight = opts.dropHeight ?? 0.25;
    this.adapt = new WebGpuAdaptiveController({
      tiers: opts.tiers || WEBGPU_ADAPT_TIERS,
      fixedTier: opts.fixedTier ?? null,
    });

    this.adapterInfo = { vendor: "", architecture: "", device: "", description: "" };
    this.adapterName = "WebGPU GPU";
    this.liveGen = 0;
    this.pendingGen = 0;
    this.booted = false;
    this.fatal = null;
    this.pageHidden = false;
    this.solver = null;
    this.session = null;
    this._device = null;
    this._cachedBundle = null;
    this._running = false;
    this._recovering = false;
    this._deviceLostWaitingUser = false;
    this._intentionalDestroy = false;
    this._simulatingLoss = false;
    this._lastGoodPosMorton = null;
    this.deviceLossCount = 0;
    this._yield = makeYielder();
    this._bootPromise = this._boot();
  }

  start() {}

  _emit(data, transfer = []) {
    // Support both in-page EventTarget and Worker postMessage if overridden
    this.dispatchEvent(new MessageEvent("message", { data }));
  }

  async _requestDeviceAndInfo() {
    if (typeof navigator === "undefined" || !navigator.gpu) {
      throw new Error("WebGPU (navigator.gpu) is not available in this browser");
    }
    const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
    if (!adapter) {
      throw new Error("No WebGPU GPU adapter was found on this device");
    }
    let rawInfo = null;
    try {
      if (adapter.info) rawInfo = adapter.info;
      else if (typeof adapter.requestAdapterInfo === "function") rawInfo = await adapter.requestAdapterInfo();
    } catch {
      rawInfo = null;
    }
    this.adapterInfo = {
      vendor: typeof rawInfo?.vendor === "string" ? rawInfo.vendor : "",
      architecture: typeof rawInfo?.architecture === "string" ? rawInfo.architecture : "",
      device: typeof rawInfo?.device === "string" ? rawInfo.device : "",
      description: typeof rawInfo?.description === "string" ? rawInfo.description : "",
    };
    this.adapterName = formatAdapterName(this.adapterInfo);

    const reqFeatures = [];
    const wantF16 = !this.forceFp32 && adapter.features.has("shader-f16");
    if (wantF16) reqFeatures.push("shader-f16");
    if (adapter.features.has("timestamp-query")) reqFeatures.push("timestamp-query");
    const device = await adapter.requestDevice({ requiredFeatures: reqFeatures });
    return { adapter, device, wantF16 };
  }

  _bindDeviceLoss(device) {
    this._device = device;
    this._intentionalDestroy = false;
    this._simulatingLoss = false;
    device.addEventListener("uncapturederror", (ev) => {
      const msg = ev?.error?.message || String(ev?.error || "WebGPU uncaptured error");
      if (/lost|destroyed|device|out of memory/i.test(msg)) {
        this._handleDeviceLost({ reason: "unknown", message: msg });
      }
    });
    device.lost.then((info) => {
      if (this._device !== device) return;
      if (this._intentionalDestroy && !this._simulatingLoss) return;
      this._simulatingLoss = false;
      this._handleDeviceLost(info || { reason: "unknown", message: "GPU device was lost" });
    });
  }

  _createSolverOnDevice(device, wantF16, bundle, tier) {
    const useF16 = Boolean(wantF16 && bundle.w16Bin && device.features.has("shader-f16"));
    // Apple Metal-3 runs fastest at BM=32 (SIMD-group 32); desktop NVIDIA/AMD/Intel GPUs
    // with high SM counts avoid wave-tail underutilization at BM=16 (188 workgroups, 2x occupancy).
    const isApple = (this.adapterInfo.vendor || "").toLowerCase().includes("apple");
    const nnBm = (useF16 && isApple) ? 32 : 16;
    return new WebGpuNedoSolver(device, bundle.meshMeta, bundle.meshBin, bundle.w32Bin, {
      useF16,
      weightsFp16Bin: bundle.w16Bin,
      nnBm,
      dt: tier.dt,
      frameDt: 1.0 / tier.tickHz,
      enableRoom: true,
      floorY: ROOM_MIN[1],
      ceilY: ROOM_MAX[1],
      roomHx: ROOM_MAX[0],
      roomHz: ROOM_MAX[2],
      enableSelfContact: true,
      enableDat: true,
      comoving: true,
      enableRigidRef: this.enableRigidRef,
      queryRadius: this.queryRadius,
      predictorDatRounds: tier.predictorDatRounds ?? 5,
      gpuWorkMultiplier: this.gpuWorkMultiplier,
      maxSubstepsPerSubmit: this.maxSubstepsPerSubmit,
      minIters: tier.minIters ?? 0,
      adaptScaleTol: tier.adaptScaleTol ?? 0.0,
      adaptGradTol: tier.adaptGradTol ?? 0.0,
    });
  }

  _isFiniteInRoom(pos3) {
    if (!pos3 || pos3.length < 3) return false;
    for (let i = 0; i < pos3.length; i += 3) {
      const x = pos3[i], y = pos3[i + 1], z = pos3[i + 2];
      if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) return false;
      if (Math.abs(x) > ROOM_MAX[0] + 0.1 || y < ROOM_MIN[1] - 0.1 || y > ROOM_MAX[1] + 0.1 || Math.abs(z) > ROOM_MAX[2] + 0.1) {
        return false;
      }
    }
    return true;
  }

  async _recreateDeviceAndRestore() {
    if (!this._cachedBundle) {
      throw new Error("Solver bundle not loaded");
    }
    const oldSolver = this.solver;
    this.solver = null;
    if (oldSolver) {
      try { oldSolver.destroy(); } catch {}
    }

    const { device, wantF16 } = await this._requestDeviceAndInfo();
    this._bindDeviceLoss(device);

    const tier = this.adapt.currentTier;
    const solver = this._createSolverOnDevice(device, wantF16, this._cachedBundle, tier);
    const presetId = this.session ? this.session.presetId : 1;
    solver.setMaterial(presetId);
    if (this.session) {
      solver.setConfig({ gravity: this.session.solverGravityScalar });
    }

    const backend = new WebGpuSolverBackend(solver, this._cachedBundle.meshMeta, this._cachedBundle.meshBin, tier.substeps);
    let restoredState = false;
    const savedPos = this._lastGoodPosMorton;
    if (savedPos && savedPos.length === solver.nVerts * 3 && this._isFiniteInRoom(savedPos)) {
      const zeroVel = new Float32Array(solver.nVerts * 3);
      let pinnedMask = null;
      if (this.session && this.session.pinnedVerts && this.session.pinnedVerts.size > 0) {
        pinnedMask = new Uint8Array(solver.nVerts);
        for (const mv of this.session.pinnedVerts) {
          if (mv < solver.nVerts) pinnedMask[mv] = 1;
        }
      }
      solver.setStateMorton(savedPos, zeroVel, { pinned: pinnedMask });
      backend._lastPosMorton = new Float32Array(savedPos);
      backend._lastDatMeta = await solver.forceDetect();
      restoredState = true;
    } else {
      await backend.reset(this.dropHeight);
    }

    this.solver = solver;
    if (this.session) {
      this.session.backend = backend;
      this.session.setAdaptationTier(tier);
      this.session._sceneDirty = true;
    } else {
      this.session = new WebGpuProtocolSession(backend, {
        iterations: tier.iterations,
        adaptTierId: tier.id,
        tickHz: tier.tickHz,
      });
    }

    this._deviceLostWaitingUser = false;
    return { restoredState, tier };
  }

  async _handleDeviceLost(info) {
    if (this._recovering) return;
    this._recovering = true;
    this._running = false;
    this.deviceLossCount += 1;
    const reason = info?.reason || "unknown";
    const message = info?.message || "GPU device was reset or lost";

    this._emit({
      t: "device_lost",
      reason,
      message,
      recovering: true,
      can_restart: false,
      count: this.deviceLossCount,
      detail: `The GPU device reset (${message}). Reloading Boop on the WebGPU solver...`,
    });

    // Brief breather so Windows TDR / D3D12 driver reset settles before re-acquiring adapter
    await new Promise((r) => setTimeout(r, 250));

    try {
      const { restoredState, tier } = await this._recreateDeviceAndRestore();
      this._recovering = false;
      this._deviceLostWaitingUser = false;
      this._emit({
        t: "device_recovered",
        adapter_name: this.adapterName,
        precision: this.solver.useF16 ? "fp16" : "fp32",
        adapt_tier: tier.id,
        adapt_tier_name: tier.name,
        render_scale: tier.renderScale ?? 1.0,
        restored_state: restoredState,
        count: this.deviceLossCount,
      });
      if (this.liveGen && this.booted && !this.pageHidden) {
        this._startLoop();
      }
    } catch (err) {
      this._recovering = false;
      this._deviceLostWaitingUser = true;
      const errMsg = err?.message || String(err);
      this._emit({
        t: "device_lost",
        reason,
        message: errMsg,
        recovering: false,
        can_restart: true,
        count: this.deviceLossCount,
        detail: `The GPU device was lost (${message}) and could not restart automatically (${errMsg}). Click Restart to reload Boop.`,
      });
    }
  }

  async _restartFromUser() {
    if (this._recovering) return;
    this._recovering = true;
    this._running = false;
    this._emit({
      t: "device_lost",
      reason: "user_restart",
      message: "Restarting WebGPU solver",
      recovering: true,
      can_restart: false,
      count: this.deviceLossCount,
      detail: "Restarting the WebGPU solver and reloading Boop...",
    });
    try {
      const { restoredState, tier } = await this._recreateDeviceAndRestore();
      this._recovering = false;
      this._deviceLostWaitingUser = false;
      this._emit({
        t: "device_recovered",
        adapter_name: this.adapterName,
        precision: this.solver.useF16 ? "fp16" : "fp32",
        adapt_tier: tier.id,
        adapt_tier_name: tier.name,
        render_scale: tier.renderScale ?? 1.0,
        restored_state: restoredState,
        count: this.deviceLossCount,
      });
      if (this.liveGen && this.booted && !this.pageHidden) {
        this._startLoop();
      }
    } catch (err) {
      this._recovering = false;
      this._deviceLostWaitingUser = true;
      const errMsg = err?.message || String(err);
      this._emit({
        t: "device_lost",
        reason: "restart_failed",
        message: errMsg,
        recovering: false,
        can_restart: true,
        count: this.deviceLossCount,
        detail: `Could not restart the WebGPU GPU device (${errMsg}). Try again or open the normal preview.`,
      });
    }
  }

  async _boot() {
    try {
      this._emit({ t: "progress", fraction: 0.08, detail: "Requesting WebGPU GPU adapter" });
      const { device, wantF16 } = await this._requestDeviceAndInfo();
      this._bindDeviceLoss(device);

      this._emit({ t: "progress", fraction: 0.35, detail: "Loading Boop mesh & NeDO weights (2.0 MB)" });
      const base = this.bundleBaseUrl;
      const [meshMeta, meshBin, w32Bin, w16Bin] = await Promise.all([
        fetch(base + "boop_mesh.json").then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status} loading boop_mesh.json`);
          return r.json();
        }),
        fetch(base + "boop_mesh.bin").then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status} loading boop_mesh.bin`);
          return r.arrayBuffer();
        }),
        fetch(base + "nedo_weights.bin").then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status} loading nedo_weights.bin`);
          return r.arrayBuffer();
        }),
        wantF16
          ? fetch(base + "nedo_weights_f16.bin").then((r) => (r.ok ? r.arrayBuffer() : null)).catch(() => null)
          : Promise.resolve(null),
      ]);
      this._cachedBundle = { meshMeta, meshBin, w32Bin, w16Bin };

      this._emit({ t: "progress", fraction: 0.75, detail: "Compiling WGSL neural & DAT contact pipelines" });
      const initTier = this.adapt.currentTier;
      // Self-contact, DAT, and co-moving frame are ALWAYS ON (never ship Tier A!)
      this.solver = this._createSolverOnDevice(device, wantF16, this._cachedBundle, initTier);
      this.solver.setMaterial(1); // Gummy default

      const backend = new WebGpuSolverBackend(this.solver, meshMeta, meshBin, initTier.substeps);
      await backend.reset(this.dropHeight);
      this._lastGoodPosMorton = new Float32Array(backend._lastPosMorton);
      this.session = new WebGpuProtocolSession(backend, {
        iterations: initTier.iterations,
        adaptTierId: initTier.id,
        tickHz: initTier.tickHz,
      });

      this.booted = true;
      this._emit({ t: "progress", fraction: 1.0, detail: "WebGPU NeDO solver ready" });
      this._emit({
        t: "perf",
        adapter_name: this.adapterName,
        adapter_info: this.adapterInfo,
        precision: this.solver.useF16 ? "fp16" : "fp32",
        use_f16: this.solver.useF16,
        nn_bm: this.solver.nnBm,
        tick_hz: initTier.tickHz,
        adapt_tier: initTier.id,
        adapt_tier_name: initTier.name,
        render_scale: initTier.renderScale ?? 1.0,
        auto_slow_mo: Boolean(initTier.autoSlowMo),
        slow_mo_scale: initTier.slowMoScale ?? 1.0,
        substeps: initTier.substeps,
        iterations: initTier.iterations,
        dt: initTier.dt,
        ticks_per_s: 0,
        realtime_ratio: 1.0,
        sim_time: 0,
        wall_time: 0,
        tick_ms_mean: 0,
        tick_ms_p50: 0,
        tick_ms_p95: 0,
        gpu_ms_p50: null,
        gpu_ms_p95: null,
        total_ticks: 0,
        gpu_work_multiplier: this.solver.config.gpuWorkMultiplier,
        device_loss_count: this.deviceLossCount,
        too_slow: false,
      });
      if (this.pendingGen) {
        const g = this.pendingGen;
        this.pendingGen = 0;
        this._open(g);
      }
    } catch (err) {
      this.fatal = err?.message || String(err);
      this._emit({ t: "fatal", detail: this.fatal });
    }
  }

  _open(gen) {
    this.liveGen = gen;
    this._emit({ t: "open", gen });
    const burst = this.session.buildConnectBurst(true);
    this._emit({ t: "frames", gen, bufs: burst }, burst);
    this._startLoop();
  }

  async _startLoop() {
    if (this._running || this._recovering || this._deviceLostWaitingUser) return;
    this._running = true;
    let perfTicks = 0;
    let perfSumMs = 0;
    const loopStartMs = performance.now();
    const loopStartSim = this.session.simTime;
    let perfWindowStart = loopStartMs;
    let simTimeWindowStart = loopStartSim;
    let nextDeadline = loopStartMs;
    let lastTickSaturated = false;
    const perfCosts = [];
    const perfGpuCosts = [];

    try {
      while (this._running && this.liveGen && !this.pageHidden && !this._recovering && !this._deviceLostWaitingUser) {
        const tier = this.adapt.currentTier;
        const periodMs = 1000 / tier.tickHz;

        // Wait cleanly until nextDeadline without triggering Windows setTimeout(1) 15 ms timer coalescing;
        // only yield with a 1 ms GPU breather when the previous tick truly saturated (> 135% of period).
        const nowPre = performance.now();
        const waitMs = nextDeadline - nowPre;
        if (waitMs > 5.0) {
          await new Promise((r) => setTimeout(r, Math.max(1, Math.floor(waitMs - 2.5))));
        } else if (lastTickSaturated) {
          await new Promise((r) => setTimeout(r, 1));
        } else {
          await this._yield();
        }
        if (!this._running || !this.liveGen || this.pageHidden || this._recovering || this._deviceLostWaitingUser) break;

        const t0 = performance.now();
        let frames;
        try {
          frames = await this.session.tick();
        } catch (err) {
          if (!this._recovering) {
            this._running = false;
            this._handleDeviceLost({ reason: "tick_error", message: err?.message || String(err) });
          }
          break;
        }
        if (this.session.backend?._lastPosMorton) {
          if (!this._lastGoodPosMorton || this._lastGoodPosMorton.length !== this.session.backend._lastPosMorton.length) {
            this._lastGoodPosMorton = new Float32Array(this.session.backend._lastPosMorton.length);
          }
          this._lastGoodPosMorton.set(this.session.backend._lastPosMorton);
        }
        const t1 = performance.now();
        const costMs = t1 - t0;
        lastTickSaturated = costMs > Math.min(periodMs * 1.35, 38.0);
        const lastFrameMs = this.session._frameMsWindow.length
          ? this.session._frameMsWindow[this.session._frameMsWindow.length - 1]
          : null;

        if (this.liveGen && frames.length > 0) {
          this._emit({ t: "frames", gen: this.liveGen, bufs: frames }, frames);
        }

        const adaptRes = this.adapt.observeTick(costMs, lastFrameMs);
        if (adaptRes.changed) {
          this.session.setAdaptationTier(adaptRes.tier);
          this._emit({
            t: "adapt",
            adapt_tier: adaptRes.tier.id,
            adapt_tier_name: adaptRes.tier.name,
            render_scale: adaptRes.tier.renderScale ?? 1.0,
            auto_slow_mo: Boolean(adaptRes.tier.autoSlowMo),
            slow_mo_scale: adaptRes.tier.slowMoScale ?? 1.0,
          });
        }

        // Advance wall deadline by the tick period (1.0x pacing at T0..T4; smooth slow-mo at T5..T6)
        const nextPeriodMs = 1000 / this.adapt.currentTier.tickHz;
        nextDeadline += periodMs;
        if (t1 - nextDeadline > nextPeriodMs * 6.0) {
          nextDeadline = t1;
        }

        perfTicks += 1;
        perfSumMs += costMs;
        perfCosts.push(costMs);
        if (lastFrameMs != null && Number.isFinite(lastFrameMs)) perfGpuCosts.push(lastFrameMs);

        if (t1 - perfWindowStart >= 1000) {
          const secs = Math.max(0.001, (t1 - perfWindowStart) / 1000);
          const simNow = this.session.simTime;
          const simDelta = Math.max(0, simNow - simTimeWindowStart);
          const ticksPerSec = perfCosts.length / secs;
          const realtimeRatio = simDelta / secs;
          const totalWallSec = Math.max(0.001, (t1 - loopStartMs) / 1000);
          const curTier = this.adapt.currentTier;

          const sorted = perfCosts.slice().sort((a, b) => a - b);
          const sortedGpu = perfGpuCosts.slice().sort((a, b) => a - b);

          this.adapt.observePerfWindow({
            elapsedSec: secs,
            realtimeRatio,
            ticksPerSec,
            timeScale: this.session.timeScale,
            pageHidden: this.pageHidden,
          });

          const perfMsg = {
            t: "perf",
            adapter_name: this.adapterName,
            adapter_info: this.adapterInfo,
            precision: this.solver.useF16 ? "fp16" : "fp32",
            use_f16: this.solver.useF16,
            nn_bm: this.solver.nnBm,
            tick_hz: curTier.tickHz,
            adapt_tier: curTier.id,
            adapt_tier_name: curTier.name,
            render_scale: curTier.renderScale ?? 1.0,
            auto_slow_mo: Boolean(curTier.autoSlowMo),
            slow_mo_scale: curTier.slowMoScale ?? 1.0,
            substeps: curTier.substeps,
            iterations: curTier.iterations,
            dt: curTier.dt,
            ticks_per_s: ticksPerSec,
            realtime_ratio: realtimeRatio,
            sim_time: simNow,
            wall_time: totalWallSec,
            cum_realtime_ratio: Math.max(0, simNow - loopStartSim) / totalWallSec,
            tick_ms_mean: perfSumMs / perfCosts.length,
            tick_ms_p50: sorted[Math.floor(sorted.length * 0.5)],
            tick_ms_p95: sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))],
            gpu_ms_p50: sortedGpu.length ? sortedGpu[Math.floor(sortedGpu.length * 0.5)] : null,
            gpu_ms_p95: sortedGpu.length ? sortedGpu[Math.min(sortedGpu.length - 1, Math.floor(sortedGpu.length * 0.95))] : null,
            total_ticks: perfTicks,
            gpu_work_multiplier: this.solver.config.gpuWorkMultiplier,
            device_loss_count: this.deviceLossCount,
            too_slow: false, // Never kick out the player; adapt & stay playable
          };
          this._emit(perfMsg);

          perfCosts.length = 0;
          perfGpuCosts.length = 0;
          perfSumMs = 0;
          perfWindowStart = t1;
          simTimeWindowStart = simNow;
        }
      }
    } finally {
      this._running = false;
    }
  }

  postMessage(msg) {
    if (!msg || typeof msg !== "object") return;
    if (msg.t === "connect") {
      if (this.fatal) return;
      if (this.liveGen) {
        const old = this.liveGen;
        this.liveGen = 0;
        this._running = false;
        this.session?.onDisconnect();
        this._emit({ t: "close", gen: old, code: CLOSE_CODE.REPLACED, reason: "Replaced by newer connection" });
      }
      if (this.booted) this._open(msg.gen);
      else this.pendingGen = msg.gen;
    } else if (msg.t === "close") {
      if (msg.gen === this.pendingGen) this.pendingGen = 0;
      if (msg.gen === this.liveGen) {
        this.liveGen = 0;
        this._running = false;
        this.session?.onDisconnect();
      }
    } else if (msg.t === "visibility") {
      this.pageHidden = Boolean(msg.hidden);
      if (!this.pageHidden && this.liveGen && this.booted && !this._recovering && !this._deviceLostWaitingUser) {
        this._startLoop();
      }
    } else if (msg.t === "gpu_load") {
      const mult = Math.max(1.0, Math.min(32.0, Number(msg.multiplier) || 1.0));
      this.gpuWorkMultiplier = mult;
      this.solver?.setConfig({ gpuWorkMultiplier: mult });
    } else if (msg.t === "set_tier") {
      const tier = this.adapt.setFixedTier(msg.tier);
      this.session?.setAdaptationTier(tier);
      this._emit({
        t: "adapt",
        adapt_tier: tier.id,
        adapt_tier_name: tier.name,
        render_scale: tier.renderScale ?? 1.0,
        auto_slow_mo: Boolean(tier.autoSlowMo),
        slow_mo_scale: tier.slowMoScale ?? 1.0,
      });
    } else if (msg.t === "continue_anyway") {
      this.adapt.suppressTooSlow();
      if (!this.pageHidden && this.liveGen && this.booted && !this._recovering && !this._deviceLostWaitingUser) {
        this._startLoop();
      }
    } else if (msg.t === "restart_device") {
      this._restartFromUser();
    } else if (msg.t === "simulate_device_loss") {
      if (this._device && !this._recovering) {
        this._simulatingLoss = true;
        try {
          this._device.destroy();
        } catch (err) {
          this._handleDeviceLost({ reason: "simulated", message: err?.message || "Simulated GPU device loss" });
        }
      }
    } else if (msg.t === "send" && msg.gen === this.liveGen && this.session) {
      const { closeCode } = this.session.enqueueRaw(msg.buf);
      if (closeCode) {
        const gen = this.liveGen;
        this.liveGen = 0;
        this._running = false;
        this.session.onDisconnect();
        this._emit({ t: "close", gen, code: closeCode, reason: "Protocol violation" });
      }
    }
  }
}
