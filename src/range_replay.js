/**
 * Deterministic half-speed still-camera Range replay (KeyV).
 *
 * Pure ES module (no DOM / WebGL dependency) so tests can verify exact timing,
 * 2-second tail slicing, deterministic event dispatch, and still-camera playback.
 *
 * Design:
 * - While a Range run is in flight (and through the brief post-run settle tail), records
 *   compact cloned snapshots into a rolling buffer (~3.2 s).
 * - On run end (freeze()), trims and locks the exact last `windowS` (default 2.0 s) clip.
 * - Pressing V starts playback at `rate` (default 0.5x -> 4.0 s playback of the last 2.0 s)
 *   with a completely still camera (no camera tracking, pan, zoom, or shake).
 * - Replays Boop's real vertices, face anchors, real physical slabs, detached soft-body limbs,
 *   barrier broken/near-miss crack state, and Range events (break, injury beat, where, load)
 *   deterministically frame-for-frame.
 */

export const REPLAY_WINDOW_S = 2.0;
export const REPLAY_RATE = 0.5;
const RING_MAX_S = 3.5;

function cloneDetachedLimbs(list) {
  if (!Array.isArray(list) || list.length === 0) return [];
  return list.map((l) => ({
    body: l.body,
    part: l.part,
    n_surf: l.n_surf,
    seam_end: l.seam_end ? [l.seam_end[0], l.seam_end[1], l.seam_end[2]] : [0, 0, 0],
    seam_axis: l.seam_axis ? [l.seam_axis[0], l.seam_axis[1], l.seam_axis[2]] : [0, 1, 0],
    seam_radius: l.seam_radius,
    pos: l.pos ? new Float32Array(l.pos) : new Float32Array(0),
  }));
}

function cloneSlabs(list) {
  if (!Array.isArray(list) || list.length === 0) return [];
  return list.map((s) => ({
    id: s.id,
    mat_id: s.mat_id,
    mat: s.mat,
    flags: s.flags,
    pos: [s.pos[0], s.pos[1], s.pos[2]],
    half: [s.half[0], s.half[1], s.half[2]],
    quat: [s.quat[0], s.quat[1], s.quat[2], s.quat[3]],
    fold_rad: s.fold_rad,
  }));
}

function cloneDamage(dmg) {
  if (!dmg || typeof dmg !== "object") return {};
  const out = {};
  for (const [k, v] of Object.entries(dmg)) {
    if (v && typeof v === "object") out[k] = { ...v };
  }
  return out;
}

function cloneGoalBars(bars) {
  if (!bars || typeof bars !== "object") return {};
  const out = {};
  for (const [k, v] of Object.entries(bars)) {
    if (v && typeof v === "object") {
      out[k] = {
        frac: Math.max(0, Math.min(1, Number(v.frac) || 0)),
        met: Boolean(v.met),
      };
    }
  }
  return out;
}

function cloneEvents(events) {
  if (!Array.isArray(events) || events.length === 0) return [];
  return events.map((ev) => ({
    type: ev.type,
    body: ev.body,
    a: ev.a,
    b: ev.b,
    pos: ev.pos ? [ev.pos[0], ev.pos[1], ev.pos[2]] : [0, 0, 0],
    vec: ev.vec ? [ev.vec[0], ev.vec[1], ev.vec[2]] : [0, 0, 0],
    magnitude: ev.magnitude,
    param: ev.param,
  }));
}

export class RangeReplay {
  constructor({ windowS = REPLAY_WINDOW_S, rate = REPLAY_RATE } = {}) {
    this.windowS = Math.max(0.25, Number(windowS) || REPLAY_WINDOW_S);
    this.rate = Math.max(0.1, Math.min(1.0, Number(rate) || REPLAY_RATE));
    /** @type {Array<any>} */
    this.ring = [];
    /** @type {Array<any>} */
    this.clip = [];
    this.recording = false;
    this.active = false;
    this.startMs = 0;
    this.playSec = 0;
    this.durationS = 0;
    this.cursor = 0;
    this.lastFrameIdx = -1;
    /** @type {Array<any>} */
    this._pendingEvents = [];
    this.cameraLock = null;
    this.savedLive = null;
  }

  /** Begin recording a fresh run (called when phase enters 'flight'). */
  beginRun() {
    this.stop();
    this.ring.length = 0;
    this.clip.length = 0;
    this._pendingEvents.length = 0;
    this.recording = true;
    this.durationS = 0;
  }

  /** Queue a Range event (EV_RANGE) to attach to the next recorded frame. */
  pushEvent(ev) {
    if (!this.recording || !ev) return;
    this._pendingEvents.push(ev);
  }

  /** Record one rendered frame during a run. */
  record(tSec, snap) {
    if (!this.recording || !snap || !snap.pos || !snap.pos.length) return;
    const rec = {
      tSec: Number(tSec) || 0,
      frame: snap.frame || 0,
      pos: new Float32Array(snap.pos),
      anchors: snap.anchors ? new Float32Array(snap.anchors) : new Float32Array(0),
      nAnchors: snap.nAnchors || 0,
      bodies: Array.isArray(snap.bodies) ? snap.bodies.map((b) => ({ ...b })) : [],
      gravity: snap.gravity ? [snap.gravity[0], snap.gravity[1], snap.gravity[2]] : [0, -9.81, 0],
      com: snap.com ? [snap.com[0], snap.com[1], snap.com[2]] : [0, 0, 0],
      vel: snap.vel ? [snap.vel[0], snap.vel[1], snap.vel[2]] : [0, 0, 0],
      hold: Boolean(snap.hold),
      glide: Number(snap.glide) || 0,
      inFlight: Boolean(snap.inFlight),
      detachedLimbs: cloneDetachedLimbs(snap.detachedLimbs),
      slabs: cloneSlabs(snap.slabs),
      wreck: snap.wreck || null, // the wreck courses' blocks (client/src/wreck_view.js wreckRecord)
      broken: Array.isArray(snap.broken) ? snap.broken.slice() : [],
      met: Array.isArray(snap.met) ? snap.met.slice() : [],
      damage: cloneDamage(snap.damage),
      goalBars: cloneGoalBars(snap.goalBars),
      far: snap.far ? { ...snap.far } : null, // the Far Field: the solver's frame of this record and his stretch
      farState: snap.farState ? { ...snap.farState } : null,
      events: cloneEvents(this._pendingEvents),
    };
    this._pendingEvents.length = 0;
    this.ring.push(rec);
    const cutoff = rec.tSec - RING_MAX_S;
    while (this.ring.length > 2 && this.ring[0].tSec < cutoff) {
      this.ring.shift();
    }
  }

  /** Freeze the last `windowS` (2.0 s) before the end of the run into a deterministic clip. */
  freeze() {
    this.recording = false;
    this._pendingEvents.length = 0;
    if (this.ring.length < 2) {
      this.clip = this.ring.slice();
      this.durationS = 0;
      return this.clip.length;
    }
    const tEnd = this.ring[this.ring.length - 1].tSec;
    const tStart = tEnd - this.windowS;
    let first = 0;
    for (let i = this.ring.length - 1; i >= 0; i--) {
      if (this.ring[i].tSec <= tStart) {
        first = i;
        break;
      }
    }
    const raw = this.ring.slice(first);
    const baseT = raw[0].tSec;
    this.clip = raw.map((f) => ({ ...f, relT: Math.max(0, f.tSec - baseT) }));
    this.durationS = this.clip.length > 1 ? this.clip[this.clip.length - 1].relT : 0;
    return this.clip.length;
  }

  hasClip() {
    return this.clip.length >= 2 && this.durationS > 0.05;
  }

  /** Start deterministic 0.5x playback from the beginning of the frozen 2.0 s clip. */
  start(nowMs, cameraFrame = null, liveMeta = null) {
    if (this.recording) this.freeze();
    if (!this.hasClip()) return false;
    this.active = true;
    this.startMs = Number(nowMs) || 0;
    this.playSec = 0;
    this.cursor = 0;
    this.lastFrameIdx = -1;
    this.cameraLock = cameraFrame ? { ...cameraFrame } : null;
    this.savedLive = liveMeta || null;
    return true;
  }

  /** Stop playback cleanly (returns savedLive metadata so caller restores post-run visuals). */
  stop() {
    const saved = this.savedLive;
    this.active = false;
    this.playSec = 0;
    this.cursor = 0;
    this.lastFrameIdx = -1;
    this.cameraLock = null;
    this.savedLive = null;
    return saved;
  }

  /** Clear all recorded data (on stage switch / exit Range). */
  clear() {
    this.stop();
    this.recording = false;
    this.ring.length = 0;
    this.clip.length = 0;
    this._pendingEvents.length = 0;
    this.durationS = 0;
  }

  /**
   * Advance deterministic half-speed playback to `nowMs`.
   * Returns `{ frame, events, finished, progress, simDt }` or `null` when inactive.
   */
  sample(nowMs) {
    if (!this.active || !this.clip.length) return null;
    const elapsedWallS = Math.max(0, ((Number(nowMs) || 0) - this.startMs) / 1000);
    const prevPlaySec = this.playSec;
    const targetT = elapsedWallS * this.rate;
    const finished = targetT >= this.durationS;
    const clampedT = Math.min(this.durationS, targetT);
    this.playSec = clampedT;
    const simDt = Math.max(0, clampedT - prevPlaySec);

    // Advance monotonic cursor to the recorded frame at clampedT
    while (this.cursor + 1 < this.clip.length && this.clip[this.cursor + 1].relT <= clampedT) {
      this.cursor += 1;
    }
    const events = [];
    for (let i = this.lastFrameIdx + 1; i <= this.cursor; i++) {
      const fe = this.clip[i].events;
      if (fe && fe.length) {
        for (let k = 0; k < fe.length; k++) events.push(fe[k]);
      }
    }
    const isFirst = this.lastFrameIdx < 0;
    this.lastFrameIdx = this.cursor;
    const rec = this.clip[this.cursor];
    const progress = this.durationS > 1e-6 ? Math.min(1, clampedT / this.durationS) : 1;

    // Boop's vertices and face anchors blend to the next recorded frame by the play time: at half
    // speed each recorded pose held for 2 or more frames of a fast screen, then jumped. Slabs,
    // limbs and events stay frame for frame.
    let pos = rec.pos;
    let anchors = rec.anchors;
    const next = this.clip[this.cursor + 1];
    const span = next ? next.relT - rec.relT : 0;
    const w = span > 1e-6 ? Math.min(1, Math.max(0, (clampedT - rec.relT) / span)) : 0;
    // (two records on each side of a move of the Far Field's origin do not blend)
    const sameFrame = !next || ((next.far?.ox || 0) === (rec.far?.ox || 0) && (next.far?.oy || 0) === (rec.far?.oy || 0));
    if (w > 0 && sameFrame && next.pos.length === rec.pos.length) {
      pos = this._blend("pos", rec.pos, next.pos, w);
      if (next.anchors.length === rec.anchors.length) anchors = this._blend("anchors", rec.anchors, next.anchors, w);
    }

    return {
      frame: {
        frame: rec.frame,
        alpha: 1,
        dtSec: simDt > 0 ? simDt : (1 / 60) * this.rate,
        discontinuity: isFirst,
        bodies: rec.bodies,
        pos,
        anchors,
        nAnchors: rec.nAnchors,
        props: [],
        markers: [],
        detachedLimbs: rec.detachedLimbs,
        slabs: rec.slabs,
        gravity: rec.gravity,
        frameMs: 0,
        timeScale: this.rate,
      },
      meta: rec,
      events,
      finished,
      progress,
      simDt,
    };
  }

  /** ``a`` + (``b`` - ``a``) * ``w`` into a buffer kept for ``key`` (no allocation per frame). */
  _blend(key, a, b, w) {
    if (!this._scratch) this._scratch = {};
    let out = this._scratch[key];
    if (!out || out.length !== a.length) out = this._scratch[key] = new Float32Array(a.length);
    for (let i = 0; i < a.length; i++) out[i] = a[i] + (b[i] - a[i]) * w;
    return out;
  }

  getState() {
    return {
      active: this.active,
      hasClip: this.hasClip(),
      rate: this.rate,
      durationS: Number(this.durationS.toFixed(3)),
      playS: Number(this.playSec.toFixed(3)),
      frames: this.clip.length,
      cameraLock: this.cameraLock ? { ...this.cameraLock } : null,
    };
  }
}
