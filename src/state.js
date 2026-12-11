/**
 * Client protocol state: topology, TOPO_DIFF, VERTEX_ATTR, snapshot
 * interpolation (§1.4), latency probe (§3), and frame-time percentiles.
 */

import { PROP_FLAG, SNAP_FLAG, TOPO_FLAG } from "./protocol.js";
import { classifyImpactStrength } from "./feel_logic.js";

/**
 * A snapshot with an impact at least this strong (feel_logic.js classifyImpactStrength; the
 * hit-stop arms from the same strength) shows at once, with no blend from the snapshot before, so
 * the contact pose lands with the hit's effects. Lighter contacts come in most ticks while Boop
 * lies, rolls or slides: those snapshots blend, so that the body moves in each frame of a screen
 * faster than the sim's 60 Hz (on a 164 Hz screen it held for 2 or 3 frames, then jumped).
 * Only the first snapshot of a strong contact shows at once. A strong contact can last for some
 * ticks (in the stage 1 flight, the hit on the door and the landing gave 3 or 4 such snapshots in a
 * row): the snapshots after the first one blend, because each snapshot that shows at once holds
 * the pose until the next one comes.
 */
export const IMPACT_SNAP_STRENGTH = 0.5;

/**
 * Compute percentile p in [0, 1] from an array of numbers.
 * @param {number[]} values
 * @param {number} p
 */
export function percentile(values, p) {
  if (!values.length) return 0;
  const sorted = values.slice().sort((a, b) => a - b);
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.floor((sorted.length - 1) * p)));
  return sorted[idx];
}

/**
 * Shortest-path quaternion slerp into out[0..3] (x, y, z, w).
 * @param {number[]} a
 * @param {number[]} b
 * @param {number} t
 * @param {number[]} out
 */
function slerpQuat(a, b, t, out) {
  let bx = b[0];
  let by = b[1];
  let bz = b[2];
  let bw = b[3];
  let dot = a[0] * bx + a[1] * by + a[2] * bz + a[3] * bw;
  if (dot < 0) {
    dot = -dot;
    bx = -bx;
    by = -by;
    bz = -bz;
    bw = -bw;
  }
  let s0;
  let s1;
  if (dot > 0.9995) {
    s0 = 1 - t;
    s1 = t;
  } else {
    const theta = Math.acos(Math.min(1, dot));
    const sinT = Math.sin(theta);
    s0 = Math.sin((1 - t) * theta) / sinT;
    s1 = Math.sin(t * theta) / sinT;
  }
  const rx = s0 * a[0] + s1 * bx;
  const ry = s0 * a[1] + s1 * by;
  const rz = s0 * a[2] + s1 * bz;
  const rw = s0 * a[3] + s1 * bw;
  const inv = 1 / (Math.hypot(rx, ry, rz, rw) || 1);
  out[0] = rx * inv;
  out[1] = ry * inv;
  out[2] = rz * inv;
  out[3] = rw * inv;
}

export class ClientState {
  constructor() {
    /** @type {any} */
    this.hello = null;
    /** @type {any} */
    this.scene = null;
    /** @type {any} */
    this.status = { phase: "loading", progress: 0, detail: "Connecting..." };
    /** @type {any} */
    this.stats = null;
    /** @type {any} */
    this.lastMetrics = null;

    // Topology buffers (pre-allocated to HELLO.limits on HELLO)
    this.maxVerts = 0;
    this.maxTris = 0;
    this.topoEpoch = 0;
    this.nVerts = 0;
    this.nTris = 0;
    this.nBodies = 0;
    this.topoDirty = false;
    this.vattrDirty = false;
    this.resyncPending = false;

    /** @type {Uint32Array | null} */
    this.tri = null;
    /** @type {Float32Array | null} */
    this.restPos = null;
    /** @type {Uint32Array | null} */
    this.weld = null;
    /** @type {Uint16Array | null} */
    this.piece = null;
    /** @type {Uint8Array | null} */
    this.body = null;
    /** @type {Uint8Array | null} */
    this.part = null;
    /** @type {Uint8Array | null} */
    this.triMaterial = null;
    /** @type {Uint8Array | null} */
    this.vattr = null;

    // Snapshots for interpolation
    /** @type {any} */
    this.prevSnap = null;
    /** @type {any} */
    this.currSnap = null;
    /** @type {Float32Array | null} */
    this.interpPos = null;
    /** @type {Float32Array | null} */
    this.interpAnchors = null;
    this.interpProps = [];
    this.interpMarkers = [];
    this.interpDetachedLimbs = [];
    this.interpSlabs = [];
    /** @type {Map<string, Float32Array>} */
    this._detachedBufs = new Map();

    this.snapshotsReceived = 0;
    this.lastSnapshotRecvMs = 0;
    this.drawnFrame = 0;
    this.pendingDiscontinuity = false;
    this.eventLog = [];

    // Latency probe (§3)
    /** @type {Map<number, {seq: number, sendMs: number, recvMs: number | null}>} */
    this.pendingSeqs = new Map();
    /** @type {Array<{seq: number, sendMs: number, recvMs: number, drawMs: number, totalMs: number, networkMs: number}>} */
    this.latencySamples = [];

    // Frame timing
    this.lastRafMs = 0;
    /** @type {number[]} */
    this.frameTimeSamples = [];

    // Callbacks
    /** @type {((ev: any, snap: any) => void) | null} */
    this.onEvent = null;
    /** @type {(() => void) | null} */
    this.onRequestResync = null;
  }

  /**
   * Allocate topology & interpolation arrays once from HELLO.limits.
   * @param {any} hello
   */
  applyHello(hello) {
    this.hello = hello;
    const limits = hello.limits || {};
    const mv = Math.max(1024, limits.max_verts || 20000);
    const mt = Math.max(1024, limits.max_tris || 40000);
    if (mv !== this.maxVerts || mt !== this.maxTris) {
      this.maxVerts = mv;
      this.maxTris = mt;
      this.tri = new Uint32Array(mt * 3);
      this.restPos = new Float32Array(mv * 3);
      this.weld = new Uint32Array(mv);
      this.piece = new Uint16Array(mv);
      this.body = new Uint8Array(mv);
      this.part = new Uint8Array(mv);
      this.triMaterial = new Uint8Array(mt);
      this.vattr = new Uint8Array(mv * 4);
      this.interpPos = new Float32Array(mv * 3);
      const maxAnchors = Math.max(64, (limits.max_bodies || 4) * ((hello.anchors || []).length || 10));
      this.interpAnchors = new Float32Array(maxAnchors * 3);
    }
    this.topoEpoch = 0;
    this.nVerts = 0;
    this.nTris = 0;
    this.prevSnap = null;
    this.currSnap = null;
    this.resyncPending = false;
    this.pendingSeqs.clear();
  }

  /** @param {any} msg */
  applyTopology(msg) {
    if (!this.tri) return;
    const continues = (msg.flags & TOPO_FLAG.CONTINUES) !== 0;
    const oldN = this.nVerts;
    this.topoEpoch = msg.topo_epoch;
    this.nVerts = msg.n_verts;
    this.nTris = msg.n_tris;
    this.nBodies = msg.n_bodies;

    this.tri.set(msg.tri, 0);
    this.restPos.set(msg.rest_pos, 0);
    this.weld.set(msg.weld, 0);
    this.piece.set(msg.piece, 0);
    this.body.set(msg.body, 0);
    this.part.set(msg.part, 0);
    this.triMaterial.set(msg.tri_material, 0);

    // Clear attrs for new topology until VERTEX_ATTR arrives
    this.vattr.fill(0, 0, msg.n_verts * 4);
    this.topoDirty = true;
    this.vattrDirty = true;
    this.resyncPending = false;

    if (!continues || !this.currSnap || oldN === 0) {
      this.prevSnap = null;
      this.currSnap = null;
    } else if (this.currSnap && this.currSnap.pos.length < msg.n_verts * 3) {
      const extended = new Float32Array(msg.n_verts * 3);
      extended.set(this.currSnap.pos.subarray(0, Math.min(oldN, msg.n_verts) * 3));
      extended.set(msg.rest_pos.subarray(oldN * 3, msg.n_verts * 3), oldN * 3);
      this.currSnap.pos = extended;
    }
  }

  /** @param {any} msg */
  applyTopoDiff(msg) {
    if (!this.tri) return;
    if (msg.from_epoch !== this.topoEpoch) {
      // §2.3: ignore diff if not at from_epoch; next snapshot triggers resync
      return;
    }
    const oldN = this.nVerts;
    const addN = msg.n_new_verts;
    const newN = oldN + addN;
    if (newN > this.maxVerts) {
      this._triggerResync();
      return;
    }

    // 1. Append new vertices
    for (let i = 0; i < addN; i++) {
      const v = oldN + i;
      const p = msg.parent[i];
      this.restPos[v * 3] = msg.rest_pos[i * 3];
      this.restPos[v * 3 + 1] = msg.rest_pos[i * 3 + 1];
      this.restPos[v * 3 + 2] = msg.rest_pos[i * 3 + 2];
      this.weld[v] = msg.weld[i];

      // Copy VERTEX_ATTR from parent (§2.3)
      if (p < oldN) {
        this.vattr[v * 4] = this.vattr[p * 4];
        this.vattr[v * 4 + 1] = this.vattr[p * 4 + 1];
        this.vattr[v * 4 + 2] = this.vattr[p * 4 + 2];
        this.vattr[v * 4 + 3] = this.vattr[p * 4 + 3];
      }
    }
    this.nVerts = newN;

    // Extend current snapshot's pos with parent's previous position (§1.4 rule 7)
    if (this.currSnap && addN > 0) {
      const extended = new Float32Array(newN * 3);
      extended.set(this.currSnap.pos.subarray(0, oldN * 3));
      for (let i = 0; i < addN; i++) {
        const v = oldN + i;
        const p = msg.parent[i];
        if (p < oldN) {
          extended[v * 3] = extended[p * 3];
          extended[v * 3 + 1] = extended[p * 3 + 1];
          extended[v * 3 + 2] = extended[p * 3 + 2];
        } else {
          extended[v * 3] = this.restPos[v * 3];
          extended[v * 3 + 1] = this.restPos[v * 3 + 1];
          extended[v * 3 + 2] = this.restPos[v * 3 + 2];
        }
      }
      this.currSnap.pos = extended;
      this.currSnap.n_verts = newN;
    }

    // 2. Apply triangle records in array order
    for (let i = 0; i < msg.n_tri_set; i++) {
      const o = i * 5;
      const ti = msg.tri_set[o];
      const a = msg.tri_set[o + 1];
      const b = msg.tri_set[o + 2];
      const c = msg.tri_set[o + 3];
      const mat = msg.tri_set[o + 4];
      if (ti === this.nTris) {
        if (this.nTris >= this.maxTris) {
          this._triggerResync();
          return;
        }
        this.nTris++;
      }
      if (ti < this.nTris) {
        this.tri[ti * 3] = a;
        this.tri[ti * 3 + 1] = b;
        this.tri[ti * 3 + 2] = c;
        this.triMaterial[ti] = mat & 0xff;
      }
    }

    // 3. Apply vertex records in array order (wins over weld array)
    for (let i = 0; i < msg.n_vert_set; i++) {
      const o = i * 4;
      const v = msg.vert_set[o];
      const w = msg.vert_set[o + 1];
      const pc = msg.vert_set[o + 2];
      const bp = msg.vert_set[o + 3];
      if (v < this.nVerts) {
        this.weld[v] = w;
        this.piece[v] = pc & 0xffff;
        this.body[v] = bp & 0xff;
        this.part[v] = (bp >> 8) & 0xff;
      }
    }

    this.topoEpoch = msg.to_epoch;
    this.topoDirty = true;
    this.vattrDirty = true;
  }

  /** @param {any} msg */
  applyVertexAttr(msg) {
    if (!this.vattr) return;
    if (msg.topo_epoch !== this.topoEpoch) {
      // §1.4 rule 4: ignore VERTEX_ATTR of another epoch
      return;
    }
    const count = Math.min(msg.n_verts, this.nVerts) * 4;
    this.vattr.set(msg.attrs.subarray(0, count), 0);
    this.vattrDirty = true;
  }

  /**
   * Record that the client just sent a message with `seq` (§3 latency probe).
   * @param {number} seq
   * @param {number} sendMs
   */
  recordInputSent(seq, sendMs) {
    this.pendingSeqs.set(seq, { seq, sendMs, recvMs: null });
    if (this.pendingSeqs.size > 256) {
      const oldest = this.pendingSeqs.keys().next().value;
      this.pendingSeqs.delete(oldest);
    }
  }

  /**
   * Handle an arriving SNAPSHOT message (§1.4 rules 2–7).
   * @param {any} snap
   * @param {number} recvMs
   */
  applySnapshot(snap, recvMs) {
    this.snapshotsReceived++;
    this.lastSnapshotRecvMs = recvMs;

    // Record receive timestamp for latency probe
    for (const entry of this.pendingSeqs.values()) {
      if (entry.recvMs === null && snap.last_input_seq >= entry.seq) {
        entry.recvMs = recvMs;
      }
    }

    // §1.4 rule 5: ALWAYS process events even if snapshot will not be drawn
    if (snap.events && snap.events.length > 0) {
      for (const ev of snap.events) {
        this.eventLog.push({ frame: snap.frame, ...ev });
        if (this.eventLog.length > 200) this.eventLog.shift();
        if (this.onEvent) this.onEvent(ev, snap);
      }
    }

    // §1.4 rule 4: mismatch in topo_epoch or n_verts -> keep last good frame, resync once
    if (snap.topo_epoch !== this.topoEpoch || snap.n_verts !== this.nVerts) {
      this._triggerResync();
      return;
    }

    const hasImpactEvent = Boolean(
      snap.events &&
        snap.events.some(
          (ev) =>
            (ev.type === 1 || ev.type === 11) &&
            classifyImpactStrength(ev.magnitude, ev.param) >= IMPACT_SNAP_STRENGTH
        )
    );
    // The start of a strong contact: the snapshot before it had none (IMPACT_SNAP_STRENGTH)
    const impactOnset = hasImpactEvent && !(this.currSnap && this.currSnap.strongImpact);
    // Copy pos, anchors, and any detached soft-body limb streams out of the WebSocket buffer
    let copiedLimbs = null;
    if (snap.detached_limbs && snap.detached_limbs.length > 0) {
      copiedLimbs = snap.detached_limbs.map((dl) => ({
        body: dl.body,
        part: dl.part,
        n_surf: dl.n_surf,
        seam_end: [dl.seam_end[0], dl.seam_end[1], dl.seam_end[2]],
        seam_axis: [dl.seam_axis[0], dl.seam_axis[1], dl.seam_axis[2]],
        seam_radius: dl.seam_radius,
        pos: new Float32Array(dl.pos),
      }));
    }
    const stored = {
      ...snap,
      pos: new Float32Array(snap.pos),
      anchors: new Float32Array(snap.anchors),
      detached_limbs: copiedLimbs,
      recvMs,
      strongImpact: hasImpactEvent,
      impactSnap: impactOnset,
    };

    const discontinuity = (snap.flags & SNAP_FLAG.DISCONTINUITY) !== 0;
    if (discontinuity) {
      this.pendingDiscontinuity = true;
    }
    const rebased = discontinuity ? this._rebasedPrev(this.currSnap, stored) : null;
    if (rebased) {
      // The Far Field's origin moved (EXT_RANGE_FAR): the last snapshot goes into the new frame, so
      // the drawn motion has no step. The flag still tells each reader of the solver's frame.
      this.prevSnap = rebased;
      this.currSnap = stored;
    } else if (discontinuity || !this.currSnap || this.currSnap.n_verts !== stored.n_verts) {
      this.prevSnap = null;
      this.currSnap = stored;
    } else {
      this.prevSnap = this.currSnap;
      this.currSnap = stored;
    }
  }

  /**
   * The last snapshot in the frame of the new one, when only the Far Field's origin moved between
   * them (the body itself went on). Returns null for each other discontinuity.
   */
  _rebasedPrev(last, next) {
    const a = last?.far;
    const b = next?.far;
    if (!a || !b || last.n_verts !== next.n_verts || !(next.n_verts > 0)) return null;
    const dx = a.x0 - b.x0;
    const dy = a.y0 - b.y0;
    if (dx === 0 && dy === 0) return null;
    if (last.detached_limbs?.length || next.detached_limbs?.length) return null;
    // The same body, a tick later: its first vertex is near its last place
    if (Math.abs(last.pos[0] + dx - next.pos[0]) > 12 || Math.abs(last.pos[1] + dy - next.pos[1]) > 12) return null;
    const move = (src) => {
      const out = new Float32Array(src);
      for (let i = 0; i + 2 < out.length; i += 3) {
        out[i] += dx;
        out[i + 1] += dy;
      }
      return out;
    };
    return {
      ...last,
      pos: move(last.pos),
      anchors: move(last.anchors),
      props: [],
      markers: [],
      slabs: [],
    };
  }

  _triggerResync() {
    if (!this.resyncPending) {
      this.resyncPending = true;
      if (this.onRequestResync) this.onRequestResync();
    }
  }

  /**
   * Sample interpolated state for the current animation frame.
   * Returns null if no drawable snapshot exists yet.
   * @param {number} nowMs
   */
  sampleFrame(nowMs) {
    let dtSec = 1 / 60;
    if (this.lastRafMs > 0) {
      const dtMs = nowMs - this.lastRafMs;
      if (dtMs > 0 && dtMs < 1000) {
        this.frameTimeSamples.push(dtMs);
        if (this.frameTimeSamples.length > 500) this.frameTimeSamples.shift();
        dtSec = Math.min(0.1, Math.max(0.001, dtMs * 0.001));
      }
    }
    this.lastRafMs = nowMs;

    const curr = this.currSnap;
    if (!curr || !this.interpPos || this.nVerts === 0) return null;

    const prev = this.prevSnap;
    let alpha = 1.0;
    if (prev && prev.n_verts === curr.n_verts && !curr.impactSnap) {
      const spanMs = Math.max(4, (curr.server_time - prev.server_time) * 1000);
      const elapsed = Math.max(0, nowMs - curr.recvMs);
      // Weight > 0 on the first rAF after curr arrives so §3 latency probe resolves cleanly
      alpha = Math.min(1.0, Math.max(0.05, elapsed / spanMs));
    }

    // Positions
    const n3 = this.nVerts * 3;
    const outPos = this.interpPos;
    if (alpha >= 0.999 || !prev || prev.n_verts !== curr.n_verts) {
      outPos.set(curr.pos.subarray(0, n3), 0);
    } else {
      const p0 = prev.pos;
      const p1 = curr.pos;
      const inv = 1.0 - alpha;
      for (let i = 0; i < n3; i++) {
        outPos[i] = p0[i] * inv + p1[i] * alpha;
      }
    }

    // Anchors
    const nA3 = curr.anchors.length;
    const outAnc = this.interpAnchors;
    if (alpha >= 0.999 || !prev || prev.anchors.length !== nA3) {
      outAnc.set(curr.anchors.subarray(0, nA3), 0);
    } else {
      const a0 = prev.anchors;
      const a1 = curr.anchors;
      const inv = 1.0 - alpha;
      for (let i = 0; i < nA3; i++) {
        outAnc[i] = a0[i] * inv + a1[i] * alpha;
      }
    }

    // Props (matched by id, skip interpolation if PROP_FLAG.NEW)
    this.interpProps.length = 0;
    const prevPropMap = prev ? new Map(prev.props.map((p) => [p.prop, p])) : null;
    for (const p1 of curr.props) {
      const isNew = (p1.flags & PROP_FLAG.NEW) !== 0;
      const p0 = !isNew && prevPropMap ? prevPropMap.get(p1.prop) : null;
      if (!p0 || alpha >= 0.999) {
        this.interpProps.push(p1);
      } else {
        const inv = 1.0 - alpha;
        const q = [0, 0, 0, 1];
        slerpQuat(p0.quat, p1.quat, alpha, q);
        this.interpProps.push({
          ...p1,
          pos: [
            p0.pos[0] * inv + p1.pos[0] * alpha,
            p0.pos[1] * inv + p1.pos[1] * alpha,
            p0.pos[2] * inv + p1.pos[2] * alpha,
          ],
          quat: q,
        });
      }
    }

    // Markers (matched by (kind, slot))
    this.interpMarkers.length = 0;
    const prevMarkerMap = prev
      ? new Map(prev.markers.map((m) => [`${m.kind}:${m.slot}`, m]))
      : null;
    for (const m1 of curr.markers) {
      const m0 = prevMarkerMap ? prevMarkerMap.get(`${m1.kind}:${m1.slot}`) : null;
      if (!m0 || alpha >= 0.999) {
        this.interpMarkers.push(m1);
      } else {
        const inv = 1.0 - alpha;
        this.interpMarkers.push({
          ...m1,
          point: [
            m0.point[0] * inv + m1.point[0] * alpha,
            m0.point[1] * inv + m1.point[1] * alpha,
            m0.point[2] * inv + m1.point[2] * alpha,
          ],
          target: [
            m0.target[0] * inv + m1.target[0] * alpha,
            m0.target[1] * inv + m1.target[1] * alpha,
            m0.target[2] * inv + m1.target[2] * alpha,
          ],
        });
      }
    }

    // Detached soft-body limbs (matched by (body, part), zero-alloc buffer reuse)
    this.interpDetachedLimbs.length = 0;
    if (curr.detached_limbs && curr.detached_limbs.length > 0) {
      const prevLimbMap =
        prev && prev.detached_limbs && prev.detached_limbs.length > 0
          ? new Map(prev.detached_limbs.map((l) => [`${l.body}:${l.part}`, l]))
          : null;
      for (const l1 of curr.detached_limbs) {
        const key = `${l1.body}:${l1.part}`;
        const l0 = prevLimbMap ? prevLimbMap.get(key) : null;
        if (!l0 || l0.n_surf !== l1.n_surf || alpha >= 0.999) {
          this.interpDetachedLimbs.push(l1);
        } else {
          const nF = l1.pos.length;
          let buf = this._detachedBufs.get(key);
          if (!buf || buf.length !== nF) {
            buf = new Float32Array(nF);
            this._detachedBufs.set(key, buf);
          }
          const p0 = l0.pos;
          const p1 = l1.pos;
          const inv = 1.0 - alpha;
          for (let i = 0; i < nF; i++) buf[i] = p0[i] * inv + p1[i] * alpha;
          const ax = l0.seam_axis[0] * inv + l1.seam_axis[0] * alpha;
          const ay = l0.seam_axis[1] * inv + l1.seam_axis[1] * alpha;
          const az = l0.seam_axis[2] * inv + l1.seam_axis[2] * alpha;
          const al = Math.hypot(ax, ay, az) || 1;
          this.interpDetachedLimbs.push({
            body: l1.body,
            part: l1.part,
            n_surf: l1.n_surf,
            seam_end: [
              l0.seam_end[0] * inv + l1.seam_end[0] * alpha,
              l0.seam_end[1] * inv + l1.seam_end[1] * alpha,
              l0.seam_end[2] * inv + l1.seam_end[2] * alpha,
            ],
            seam_axis: [ax / al, ay / al, az / al],
            seam_radius: l0.seam_radius * inv + l1.seam_radius * alpha,
            pos: buf,
          });
        }
      }
    }

    // Real physical Range barrier slabs (matched by id, slerp quat + lerp pos/fold)
    this.interpSlabs.length = 0;
    if (curr.slabs && curr.slabs.length > 0) {
      const prevSlabMap =
        prev && prev.slabs && prev.slabs.length > 0
          ? new Map(prev.slabs.map((s) => [s.id, s]))
          : null;
      for (const s1 of curr.slabs) {
        const s0 = prevSlabMap ? prevSlabMap.get(s1.id) : null;
        if (!s0 || alpha >= 0.999) {
          this.interpSlabs.push(s1);
        } else {
          const inv = 1.0 - alpha;
          const q = [0, 0, 0, 1];
          slerpQuat(s0.quat, s1.quat, alpha, q);
          this.interpSlabs.push({
            id: s1.id,
            mat_id: s1.mat_id,
            mat: s1.mat,
            flags: s1.flags,
            pos: [
              s0.pos[0] * inv + s1.pos[0] * alpha,
              s0.pos[1] * inv + s1.pos[1] * alpha,
              s0.pos[2] * inv + s1.pos[2] * alpha,
            ],
            half: s1.half,
            quat: q,
            fold_rad: s0.fold_rad * inv + s1.fold_rad * alpha,
          });
        }
      }
    }

    this.drawnFrame = curr.frame;

    // Resolve latency probe entries drawn with curr as interpolation end (weight > 0)
    if (alpha > 0 && this.pendingSeqs.size > 0) {
      for (const [seq, entry] of this.pendingSeqs) {
        if (curr.last_input_seq >= seq) {
          const recvMs = entry.recvMs ?? curr.recvMs;
          this.latencySamples.push({
            seq,
            sendMs: entry.sendMs,
            recvMs,
            drawMs: nowMs,
            totalMs: Math.max(0, nowMs - entry.sendMs),
            networkMs: Math.max(0, recvMs - entry.sendMs),
          });
          if (this.latencySamples.length > 500) this.latencySamples.shift();
          this.pendingSeqs.delete(seq);
        }
      }
    }

    const discontinuity = this.pendingDiscontinuity;
    this.pendingDiscontinuity = false;

    return {
      frame: curr.frame,
      alpha,
      dtSec,
      discontinuity,
      bodies: curr.bodies,
      pos: outPos,
      anchors: outAnc,
      nAnchors: nA3 / 3,
      props: this.interpProps,
      markers: this.interpMarkers,
      detachedLimbs: this.interpDetachedLimbs,
      slabs: this.interpSlabs,
      acts: curr.acts || null, // Boop's acts in the drawn snapshot (act_fx.js)
      pilot: curr.pilot || null, // the steered flight in the drawn snapshot (server/range_pilot.py)
      far: curr.far || null, // the Far Field's state and origin of the drawn snapshot (never mixed: a move of the origin is a discontinuity)
      gravity: curr.gravity,
      frameMs: curr.frame_ms,
      timeScale: curr.time_scale,
    };
  }

  getTimingSummary() {
    const totals = this.latencySamples.map((s) => s.totalMs);
    const frameP50 = percentile(this.frameTimeSamples, 0.5);
    const frameP95 = percentile(this.frameTimeSamples, 0.95);
    const latP50 = percentile(totals, 0.5);
    const latP95 = percentile(totals, 0.95);
    return {
      frameMsP50: frameP50,
      frameMsP95: frameP95,
      frameMsSamples: this.frameTimeSamples.length,
      latencyMsP50: latP50,
      latencyMsP95: latP95,
      latencySamples: this.latencySamples.length,
      fps: frameP50 > 0 ? 1000 / frameP50 : 0,
    };
  }
}
