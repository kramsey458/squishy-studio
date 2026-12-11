/**
 * BoopMind — Formal, Deterministic Affective, Anticipatory & Episodic-Memory Brain (C13).
 *
 * Pure zero-DOM ES module driven strictly by protocol v1 data (`SNAPSHOT.bodies`,
 * `SNAPSHOT.props`, `SNAPSHOT.anchors`, `SNAPSHOT.events`, local pointer/tool
 * state, and gentle care gestures). 100% deterministic given a seed and input
 * stream so scripted narrative tests can assert exact emotional & reflex trajectories.
 *
 * Outputs per tick:
 * - `regime`        ("idle"|"curious"|"affectionate"|"brace"|"flinch"|"cower"|"sulk"|"dizzy"|"exhausted"|"forgiving")
 * - `faceRequest`   (stateOverride, expressionBias, anticipationLevel, anticipationDir)
 * - `gazeTarget`    (worldPos, weight, reason)
 * - `voiceTriggers` (rate-limited discrete vocal cues)
 * - `bracingIntent` (level, direction, crouchBias, armGuard, stiffnessBoost, leanAway, stun, clingToHand)
 */

import { BODY_FLAG, EVENT_TYPE, PROP_FLAG } from "./protocol.js";

/** Protocol buddy state IDs (§2.9, mirrors face_logic.js BUDDY_STATE). */
export const MIND_FACE_STATE = Object.freeze({
  IDLE: 0,
  LOOK: 1,
  LEAN: 2,
  FLINCH: 3,
  DAZED: 4,
  GET_UP: 5,
  LIMP: 6,
  HELD: 7,
  AIRBORNE: 8,
  FROZEN: 9,
  HAPPY: 10,
});

/** Protocol tool IDs (§2.9). */
export const TOOL_ID = Object.freeze({
  GRAB: 0,
  POKE: 1,
  PIN: 2,
  BALL: 3,
  CRATE: 4,
  BOWLING_BALL: 5,
  BAT: 6,
  GRAVITY_FLIP: 7,
  ZERO_G: 8,
  SLOW_MOTION: 9,
  FAN: 10,
  VORTEX: 11,
  FREEZE_RAY: 12,
  SOFTEN_RAY: 13,
  STICKY: 14,
  BLADE: 15,
  SHOCKWAVE: 16,
  HEAL: 17,
  SECOND_BODY: 18,
});

/** Map prop kind (0 ball, 1 crate, 2 bowling_ball, 3 bat) -> corresponding tool ID. */
const PROP_KIND_TO_TOOL = Object.freeze({
  0: TOOL_ID.BALL,
  1: TOOL_ID.CRATE,
  2: TOOL_ID.BOWLING_BALL,
  3: TOOL_ID.BAT,
});

/** Tools treated as intrinsically threatening when lunging toward Boop. */
const HAZARDOUS_TOOLS = new Set([
  TOOL_ID.POKE,
  TOOL_ID.BOWLING_BALL,
  TOOL_ID.BAT,
  TOOL_ID.FREEZE_RAY,
  TOOL_ID.BLADE,
  TOOL_ID.SHOCKWAVE,
]);

export const MIND_DEFAULTS = Object.freeze({
  seed: 0x20261206,
  bodyId: 0,
  initialArousal: 0.15,
  initialValence: 0.12,
  initialTrust: 0.55,
  loomingHorizonSec: 0.35,
  loomingMinSpeed: 1.2,
  bodyRadiusM: 0.12,
  sulkMaxDurationSec: 9.0,
  maxEpisodes: 32,
});

function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

function finiteOr(x, fallback) {
  return Number.isFinite(x) ? x : fallback;
}

/**
 * Deterministic xorshift32 PRNG returning floats in [0, 1).
 */
function createSeededRng(seed) {
  let state = (seed >>> 0) || 0x9e3779b9;
  return () => {
    state ^= state << 13;
    state ^= state >>> 17;
    state ^= state << 5;
    state = state >>> 0;
    return state / 0x100000000;
  };
}

/**
 * Deterministic affective, looming-reflex, and episodic-memory brain for Boop.
 */
export class BoopMind {
  /**
   * @param {Partial<typeof MIND_DEFAULTS>} [opts]
   */
  constructor(opts = {}) {
    this.cfg = { ...MIND_DEFAULTS, ...opts };
    this.bodyId = this.cfg.bodyId;
    this._rand = createSeededRng(this.cfg.seed);

    this.reset();
  }

  /** Reset emotional, memory, and kinematic tracker states deterministically. */
  reset() {
    this._rand = createSeededRng(this.cfg.seed);
    this.time = 0.0;

    // Five core bounded affective & physiological variables
    this.arousal = clamp(this.cfg.initialArousal, 0, 1);
    this.valence = clamp(this.cfg.initialValence, -1, 1);
    this.trust = clamp(this.cfg.initialTrust, 0, 1);
    this.fatigue = 0.0;
    this.dizzy = 0.0;

    // Trauma, injury, forgiveness & sulk timers
    this.stun = 0.0;
    this.flinchTimer = 0.0;
    this.injury = false;
    this.sulkTimer = 0.0;
    this.forgivingTimer = 0.0;
    this.calmTimeSinceTrauma = 0.0;
    this._wasLowTrust = false;

    // Episodic memory tables (toolId -> threat [0..1] and affinity [0..1])
    /** @type {Map<number, number>} */
    this.toolThreat = new Map();
    /** @type {Map<number, number>} */
    this.toolAffinity = new Map();
    /** @type {Array<{ time: number, kind: string, toolId: number | null, intensity: number, valenceDelta: number }>} */
    this.episodes = [];

    // Kinematic trackers (for velocity, head spin, looming TTC)
    this._prevHeadPos = null;
    this._prevHeadForward = null;
    this._bodyVel = [0, 0, 0];
    /** @type {Map<number, { pos: number[], kind: number }>} */
    this._propHistory = new Map();
    this._prevCursorPos = null;
    this._activeToolId = TOOL_ID.GRAB;
    this._recentToolId = TOOL_ID.GRAB;
    this._recentToolAge = 0;

    // Voice cue cooldowns (cueName -> next allowed time)
    /** @type {Map<string, number>} */
    this._voiceCooldown = new Map();

    // Current regime & outputs
    this.regime = "idle";
    this.looming = 0.0;
    this.loomingTau = Infinity;
    this.loomingDir = [0, 0, 1];
    this.loomingPos = [0, 0.25, 0.5];
    this._serverMood = null;
  }

  /**
   * Handle a world reset (`cmd: "reset"` / full scene rebuild):
   * - Clears acute physical shock (flinch, stun, dizzy, fatigue, injury, sulk, kinematic trackers)
   *   so Boop starts physically fresh and uninjured in the reset room.
   * - Preserves episodic tool memory (toolThreat, toolAffinity, episodes) and retains 70% of
   *   learned trust/valence toward baseline so Boop visibly remembers how the player treated him!
   */
  onWorldReset() {
    this.arousal = clamp(this.cfg.initialArousal, 0, 1);
    this.trust = clamp(this.trust * 0.7 + this.cfg.initialTrust * 0.3, 0, 1);
    this.valence = clamp(this.valence * 0.5 + this.cfg.initialValence * 0.5, -1, 1);
    this.fatigue = 0.0;
    this.dizzy = 0.0;
    this.stun = 0.0;
    this.flinchTimer = 0.0;
    this.injury = false;
    this.sulkTimer = 0.0;
    this.forgivingTimer = 0.0;
    this.calmTimeSinceTrauma = 0.0;
    this._prevHeadPos = null;
    this._prevHeadForward = null;
    this._bodyVel[0] = 0;
    this._bodyVel[1] = 0;
    this._bodyVel[2] = 0;
    this._propHistory.clear();
    this._prevCursorPos = null;
    this.looming = 0.0;
    this.loomingTau = Infinity;
    this.regime = "idle";
    this._serverMood = null;
  }

  /**
   * Sync optional additive server mood state (`SCENE.mood[]`, PROTOCOL.md §7).
   * Keeps client face expressions aligned with server body reflexes (cower, brace, curl, affectionate).
   * @param {{ fear?: number, trust?: number, stun?: number, mode?: string } | null} mood
   */
  syncServerMood(mood) {
    if (!mood || typeof mood !== "object") {
      this._serverMood = null;
      return;
    }
    const fear = clamp(finiteOr(mood.fear, 0.15), 0, 1);
    const trust = clamp(finiteOr(mood.trust, this.trust), 0, 1);
    const stun = Math.max(0, finiteOr(mood.stun, 0));
    const mode = typeof mood.mode === "string" ? mood.mode : "idle";
    this._serverMood = { fear, trust, stun, mode };
    this.trust = clamp(this.trust * 0.5 + trust * 0.5, 0, 1);
    if (fear >= 0.4) {
      this.arousal = Math.max(this.arousal, clamp(fear * 0.85, 0, 1));
    }
    if (stun > 0) {
      this.stun = Math.max(this.stun, clamp(stun, 0, 1));
    }
  }

  /** Get episodic threat level H[toolId] in [0, 1]. */
  getToolThreat(toolId) {
    return this.toolThreat.get(toolId) || 0.0;
  }

  /** Get episodic positive affinity in [0, 1]. */
  getToolAffinity(toolId) {
    return this.toolAffinity.get(toolId) || 0.0;
  }

  _recordEpisode(kind, toolId, intensity, valenceDelta) {
    this.episodes.push({
      time: Number(this.time.toFixed(3)),
      kind,
      toolId: toolId ?? null,
      intensity: Number(clamp(intensity, 0, 10).toFixed(3)),
      valenceDelta: Number(valenceDelta.toFixed(3)),
    });
    if (this.episodes.length > this.cfg.maxEpisodes) {
      this.episodes.shift();
    }
  }

  _raiseToolThreat(toolId, delta) {
    if (toolId === null || toolId === undefined || toolId < 0) return;
    const prev = this.toolThreat.get(toolId) || 0;
    this.toolThreat.set(toolId, clamp(prev + delta, 0, 1));
    // Hurting Boop with a tool erodes positive affinity for it
    const aff = this.toolAffinity.get(toolId) || 0;
    if (aff > 0) this.toolAffinity.set(toolId, Math.max(0, aff - delta * 0.7));
  }

  _raiseToolAffinity(toolId, delta) {
    if (toolId === null || toolId === undefined || toolId < 0) return;
    const prev = this.toolAffinity.get(toolId) || 0;
    this.toolAffinity.set(toolId, clamp(prev + delta, 0, 1));
    const thr = this.toolThreat.get(toolId) || 0;
    if (thr > 0) this.toolThreat.set(toolId, Math.max(0, thr - delta * 0.35));
  }

  _emitVoice(outList, cue, cooldownSec = 0.8) {
    const nextAllowed = this._voiceCooldown.get(cue) || -Infinity;
    if (this.time >= nextAllowed) {
      outList.push(cue);
      this._voiceCooldown.set(cue, this.time + cooldownSec);
    }
  }

  /**
   * Process a single protocol event (EVENT_TYPE.IMPACT, TEAR, HEAL, TOOL, SLIVER, ...).
   * Can be called directly OR passed via `step({ events: [...] })`.
   *
   * @param {any} ev Protocol EventRecord
   * @param {{ activeTool?: number, propKinds?: Map<number, number> }} [ctx]
   * @param {string[]} [voiceOut]
   */
  handleEvent(ev, ctx = {}, voiceOut = []) {
    if (!ev) return;
    if (ev.body !== undefined && ev.body !== 0xff && ev.body !== this.bodyId) {
      return;
    }

    const activeTool = ctx.activeTool ?? this._activeToolId;

    if (ev.type === EVENT_TYPE.TOOL) {
      this._recentToolId = ev.a;
      this._recentToolAge = 0;
      return;
    }

    if (ev.type === EVENT_TYPE.IMPACT) {
      const imp = Math.max(0, finiteOr(ev.magnitude, 0));
      const speed = Math.max(0, finiteOr(ev.param, 0));
      const norm = clamp(imp / 4.0, 0, 1);
      if (imp < 0.15 && speed < 0.8) return; // negligible gentle contact

      // Determine responsible tool from party code `b` (prop -> tool) or active/recent tool
      let blameTool = null;
      const partyTag = (ev.b >>> 28) & 0xf;
      const partySub = ev.b & 0x0fffffff;
      if (partyTag === 2) {
        const pk = ctx.propKinds?.get(partySub) ?? this._propHistory.get(partySub)?.kind;
        if (pk !== undefined && PROP_KIND_TO_TOOL[pk] !== undefined) {
          blameTool = PROP_KIND_TO_TOOL[pk];
        } else {
          blameTool = activeTool;
        }
      } else if (this._recentToolAge < 1.2) {
        blameTool = this._recentToolId;
      } else {
        blameTool = activeTool;
      }

      // Trauma pulse per formal model: dA = +0.55*norm, dV = -0.45*norm, dT = -0.25*norm
      const dA = 0.55 * norm;
      const dV = -0.45 * norm;
      const dT = -0.25 * norm;
      this.arousal = clamp(this.arousal + dA, 0, 1);
      this.valence = clamp(this.valence + dV, -1, 1);
      this.trust = clamp(this.trust + dT, 0, 1);
      this.fatigue = clamp(this.fatigue + 0.16 * norm, 0, 1);

      // Heavy slams also accumulate concussion dizziness (3 hard slams -> dizzy > 0.55!)
      if (imp >= 2.0 || speed >= 4.0) {
        const slamConcussion = clamp(0.24 + 0.14 * norm, 0.2, 0.42);
        this.dizzy = clamp(this.dizzy + slamConcussion, 0, 1);
        this.stun = clamp(Math.max(this.stun, 0.45 + 0.5 * norm), 0, 1);
      }

      if (norm >= 0.25) {
        this.flinchTimer = Math.max(this.flinchTimer, 0.24 + 0.18 * norm);
        this.calmTimeSinceTrauma = 0;
        if (this.trust < 0.35) {
          this.sulkTimer = Math.min(this.cfg.sulkMaxDurationSec, Math.max(this.sulkTimer, 4.5));
          this._wasLowTrust = true;
        }
        this._raiseToolThreat(blameTool, 0.35 * Math.max(0.5, norm));
        this._recordEpisode("impact", blameTool, imp, dV);
        if (norm >= 0.55) {
          this._emitVoice(voiceOut, "groan", 0.45);
        } else {
          this._emitVoice(voiceOut, "gasp", 0.35);
        }
      }
      return;
    }

    if (ev.type === EVENT_TYPE.TEAR) {
      const blameTool = this._recentToolAge < 1.5 ? this._recentToolId : activeTool;
      this.arousal = clamp(this.arousal + 0.8, 0, 1);
      this.valence = clamp(this.valence - 0.7, -1, 1);
      this.trust = clamp(this.trust - 0.45, 0, 1);
      this.fatigue = clamp(this.fatigue + 0.28, 0, 1);
      this.stun = clamp(Math.max(this.stun, 0.75), 0, 1);
      this.flinchTimer = Math.max(this.flinchTimer, 0.55);
      this.injury = true;
      this.calmTimeSinceTrauma = 0;
      this.sulkTimer = this.cfg.sulkMaxDurationSec;
      this._wasLowTrust = true;

      // Strong episodic fear of the exact tool that tore a limb!
      this._raiseToolThreat(blameTool, 0.72);
      this._recordEpisode("tear", blameTool, finiteOr(ev.magnitude, 0.01) * 100, -0.7);
      this._emitVoice(voiceOut, "whimper", 0.5);
      return;
    }

    if (ev.type === EVENT_TYPE.HEAL) {
      const prevTrust = this.trust;
      this.valence = clamp(this.valence + 0.5, -1, 1);
      this.trust = clamp(this.trust + 0.25, 0, 1);
      this.fatigue *= 0.4;
      this.dizzy *= 0.35;
      this.stun = 0;
      this.flinchTimer = 0;
      this.injury = false;
      this.sulkTimer = 0;

      // Partial forgiveness on tool threats (remembers trauma lightly, doesn't stay broken)
      for (const [tid, val] of this.toolThreat.entries()) {
        this.toolThreat.set(tid, val * 0.75);
      }

      if (this._wasLowTrust || prevTrust < 0.35) {
        this._wasLowTrust = true;
      }
      this._recordEpisode("heal", TOOL_ID.HEAL, 1.0, 0.5);
      this._emitVoice(voiceOut, "relief_chirp", 0.5);
    }
  }

  /**
   * Advance BoopMind by `dt` seconds from one protocol snapshot + local input state.
   *
   * @param {{
   *   dt: number,
   *   body?: { state?: number, flags?: number, tear_progress?: number, core_speed?: number, n_pieces?: number } | null,
   *   headPos?: number[] | Float32Array | null,
   *   headForward?: number[] | Float32Array | null,
   *   headAngVel?: number,
   *   props?: Array<{ prop: number, kind: number, flags?: number, pos: number[], vel?: number[], radius?: number }>,
   *   events?: any[],
   *   activeTool?: number,
   *   cursorWorldPos?: number[] | null,
   *   cursorVel?: number[] | null,
   *   cursorActing?: boolean,
   *   gentlePet?: boolean,
   *   petIntensity?: number,
   *   discontinuity?: boolean,
   * }} input
   */
  step(input) {
    const dt = clamp(finiteOr(input?.dt, 1 / 60), 0, 0.15);
    this.time += dt;
    this._recentToolAge += dt;

    const voiceTriggers = [];
    const body = input?.body || null;
    const flags = body ? body.flags || 0 : 0;
    const isGrabbed = (flags & BODY_FLAG.GRABBED) !== 0;
    const isTorn = (flags & BODY_FLAG.TORN) !== 0;
    const tearProg = clamp(finiteOr(body?.tear_progress, 0), 0, 1.5);
    const coreSpeed = Math.max(0, finiteOr(body?.core_speed, 0));
    const discontinuity = Boolean(input?.discontinuity);

    if (isTorn) this.injury = true;

    const activeTool = input?.activeTool ?? this._activeToolId;
    this._activeToolId = activeTool;
    if (input?.cursorActing) {
      this._recentToolId = activeTool;
      this._recentToolAge = 0;
    }

    // 1. Track Boop's head position, velocity, and angular speed (spin dizziness)
    const headPos = input?.headPos
      ? [finiteOr(input.headPos[0], 0), finiteOr(input.headPos[1], 0.32), finiteOr(input.headPos[2], 0)]
      : [0, 0.32, 0];

    if (discontinuity || !this._prevHeadPos || dt <= 1e-5) {
      this._bodyVel[0] = 0;
      this._bodyVel[1] = 0;
      this._bodyVel[2] = 0;
    } else {
      const invDt = 1.0 / dt;
      this._bodyVel[0] = (headPos[0] - this._prevHeadPos[0]) * invDt;
      this._bodyVel[1] = (headPos[1] - this._prevHeadPos[1]) * invDt;
      this._bodyVel[2] = (headPos[2] - this._prevHeadPos[2]) * invDt;
    }
    this._prevHeadPos = [headPos[0], headPos[1], headPos[2]];

    let headSpinRadS = Math.abs(finiteOr(input?.headAngVel, 0));
    if (input?.headForward && !discontinuity && dt > 1e-5) {
      const f = input.headForward;
      const fl = Math.hypot(f[0], f[1], f[2]) || 1;
      const fx = f[0] / fl;
      const fy = f[1] / fl;
      const fz = f[2] / fl;
      if (this._prevHeadForward) {
        const dot = clamp(
          fx * this._prevHeadForward[0] +
            fy * this._prevHeadForward[1] +
            fz * this._prevHeadForward[2],
          -1,
          1
        );
        const ang = Math.acos(dot);
        headSpinRadS = Math.max(headSpinRadS, ang / dt);
      }
      this._prevHeadForward = [fx, fy, fz];
    } else if (discontinuity) {
      this._prevHeadForward = null;
    }

    // Build prop kind lookup for event attribution
    const propKinds = new Map();
    const props = input?.props || [];
    for (let i = 0; i < props.length; i++) {
      propKinds.set(props[i].prop, props[i].kind);
    }

    // 2. Process discrete protocol events
    const events = input?.events || [];
    for (let i = 0; i < events.length; i++) {
      this.handleEvent(events[i], { activeTool, propKinds }, voiceTriggers);
    }

    // 3. Gentle care / petting detection
    const gentleGrab = isGrabbed && coreSpeed < 0.35 && tearProg < 0.2;
    const isPetting = Boolean(input?.gentlePet) || gentleGrab;
    const petStr = clamp(finiteOr(input?.petIntensity, 1.0), 0.2, 1.5);
    if (isPetting && dt > 0) {
      this.valence = clamp(this.valence + 0.18 * petStr * dt, -1, 1);
      this.trust = clamp(this.trust + 0.14 * petStr * dt, 0, 1);
      this.arousal = clamp(this.arousal - 0.15 * dt, 0, 1);
      this.sulkTimer = Math.max(0, this.sulkTimer - 1.5 * dt);
      this._raiseToolAffinity(activeTool, 0.18 * petStr * dt);

      if (this.trust > 0.68 && this.valence > 0.35) {
        this._emitVoice(voiceTriggers, "purr", 1.2);
      }
    }

    // 4. Looming reflex estimator: tau = d / v_toward across props and hazardous cursors
    let bestLooming = 0.0;
    let bestTau = Infinity;
    let bestDir = [0, 0, 1];
    let bestPos = [headPos[0], headPos[1], headPos[2] + 0.5];
    const seenProps = new Set();

    const evalCandidate = (pos, vel, extraRadius) => {
      const rx = pos[0] - headPos[0];
      const ry = pos[1] - headPos[1];
      const rz = pos[2] - headPos[2];
      const centerDist = Math.hypot(rx, ry, rz);
      if (centerDist < 1e-4) return;
      const ux = rx / centerDist;
      const uy = ry / centerDist;
      const uz = rz / centerDist;
      // Relative closing speed toward Boop: -(v_threat - v_boop) . u
      const rvx = vel[0] - this._bodyVel[0];
      const rvy = vel[1] - this._bodyVel[1];
      const rvz = vel[2] - this._bodyVel[2];
      const vToward = -(rvx * ux + rvy * uy + rvz * uz);
      if (vToward <= this.cfg.loomingMinSpeed) return;

      const surfaceDist = Math.max(0.01, centerDist - (this.cfg.bodyRadiusM + extraRadius));
      const tau = surfaceDist / vToward;
      if (tau < this.cfg.loomingHorizonSec) {
        const L = clamp(1.0 - tau / this.cfg.loomingHorizonSec, 0, 1);
        if (L > bestLooming) {
          bestLooming = L;
          bestTau = tau;
          bestDir = [ux, uy, uz];
          bestPos = [pos[0], pos[1], pos[2]];
        }
      }
    };

    for (let i = 0; i < props.length; i++) {
      const pr = props[i];
      seenProps.add(pr.prop);
      const prev = this._propHistory.get(pr.prop);
      const isNew = ((pr.flags || 0) & PROP_FLAG.NEW) !== 0;
      let vel = pr.vel || null;
      if (!vel && prev && !isNew && !discontinuity && dt > 1e-5) {
        vel = [
          (pr.pos[0] - prev.pos[0]) / dt,
          (pr.pos[1] - prev.pos[1]) / dt,
          (pr.pos[2] - prev.pos[2]) / dt,
        ];
      }
      this._propHistory.set(pr.prop, { pos: [pr.pos[0], pr.pos[1], pr.pos[2]], kind: pr.kind });
      if (vel) {
        const propRad = finiteOr(pr.radius, pr.kind === 2 ? 0.08 : 0.06);
        evalCandidate(pr.pos, vel, propRad);
      }
    }
    for (const id of Array.from(this._propHistory.keys())) {
      if (!seenProps.has(id)) this._propHistory.delete(id);
    }

    // Cursor threat check (active bat/blade/shockwave or feared tool lunging at Boop)
    const cursorPos = input?.cursorWorldPos || null;
    if (cursorPos) {
      let cVel = input?.cursorVel || null;
      if (!cVel && this._prevCursorPos && !discontinuity && dt > 1e-5) {
        cVel = [
          (cursorPos[0] - this._prevCursorPos[0]) / dt,
          (cursorPos[1] - this._prevCursorPos[1]) / dt,
          (cursorPos[2] - this._prevCursorPos[2]) / dt,
        ];
      }
      this._prevCursorPos = [cursorPos[0], cursorPos[1], cursorPos[2]];
      const isHazard =
        (HAZARDOUS_TOOLS.has(activeTool) && (input?.cursorActing || activeTool === TOOL_ID.BAT || activeTool === TOOL_ID.BLADE)) ||
        this.getToolThreat(activeTool) > 0.45;
      if (isHazard && cVel) {
        evalCandidate(cursorPos, cVel, 0.05);
      }
    } else {
      this._prevCursorPos = null;
    }

    this.looming = bestLooming;
    this.loomingTau = bestTau;
    this.loomingDir = bestDir;
    this.loomingPos = bestPos;

    if (bestLooming > 0.35 && dt > 0) {
      this.arousal = clamp(this.arousal + 0.45 * bestLooming * dt, 0, 1);
    }

    // 5. Continuous dynamics: dizziness, fatigue, homeostatic decay, forgiveness
    if (dt > 0) {
      // Spin dizziness rises above 6 rad/s, decays with tau_D = 4.0 s
      if (headSpinRadS > 6.0) {
        const spinExcess = (headSpinRadS - 6.0) / 8.0;
        this.dizzy = clamp(this.dizzy + clamp(spinExcess, 0.15, 1.0) * 0.95 * dt, 0, 1);
      } else {
        this.dizzy *= Math.exp(-dt / 4.0);
        if (this.dizzy < 0.005) this.dizzy = 0;
      }

      // Exertion fatigue from high speed or heavy stretching; recovers when calm
      const exertion = clamp((coreSpeed - 1.5) / 6.0, 0, 1) * 0.12 + tearProg * 0.18;
      if (exertion > 0.01) {
        this.fatigue = clamp(this.fatigue + exertion * dt, 0, 1);
      } else {
        this.fatigue *= Math.exp(-dt / 14.0);
        if (this.fatigue < 0.005) this.fatigue = 0;
      }

      // Homeostatic decay: A -> 0.15 (tau=6s), V -> 0.2*T (tau=12s)
      const aTarget = 0.15;
      this.arousal += (aTarget - this.arousal) * (1.0 - Math.exp(-dt / 6.0));
      const vTarget = 0.2 * this.trust;
      this.valence += (vTarget - this.valence) * (1.0 - Math.exp(-dt / 12.0));

      // Natural slow forgiveness over calm time (prevents permanent sulking)
      this.calmTimeSinceTrauma += dt;
      if (this.calmTimeSinceTrauma > 4.0 && !this.injury && this.trust < 0.5) {
        this.trust = clamp(this.trust + 0.032 * dt, 0, 0.52);
      }

      // Unified forgiveness transition: any recovery from low trust (<0.35) to >=0.45
      if (this._wasLowTrust && this.trust >= 0.45) {
        this.forgivingTimer = Math.max(this.forgivingTimer, 2.2);
        this._wasLowTrust = false;
        this._emitVoice(voiceTriggers, "relief_chirp", 1.5);
      }

      // Very gentle long-term memory decay (tau = 90s) so tools stay feared across play
      const memDecay = Math.exp(-dt / 90.0);
      for (const [tid, val] of this.toolThreat.entries()) {
        const next = val * memDecay;
        if (next < 0.01) this.toolThreat.delete(tid);
        else this.toolThreat.set(tid, next);
      }

      // Decay short timers
      this.flinchTimer = Math.max(0, this.flinchTimer - dt);
      this.sulkTimer = Math.max(0, this.sulkTimer - dt);
      this.forgivingTimer = Math.max(0, this.forgivingTimer - dt);
      this.stun *= Math.exp(-dt / 0.9);
      if (this.stun < 0.01) this.stun = 0;
    }

    // 6. Deterministic regime selection (strict priority order)
    const activeToolThreat = this.getToolThreat(activeTool);
    const toolFeared = activeToolThreat >= 0.45;
    let regime = "idle";
    if (this.flinchTimer > 0.02) {
      regime = "flinch";
    } else if (this.looming > 0.4) {
      regime = "brace";
      this._emitVoice(voiceTriggers, "gasp", 0.6);
    } else if (this.dizzy > 0.55) {
      regime = "dizzy";
      this._emitVoice(voiceTriggers, "groan", 1.8);
    } else if (toolFeared && (this.trust < 0.48 || activeToolThreat >= 0.6)) {
      regime = "cower";
      this._emitVoice(voiceTriggers, "whimper", 2.0);
    } else if (this.forgivingTimer > 0.02) {
      regime = "forgiving";
    } else if (this.trust < 0.3 && this.sulkTimer > 0.02) {
      regime = "sulk";
    } else if (this.fatigue > 0.75) {
      regime = "exhausted";
      this._emitVoice(voiceTriggers, "sigh", 2.5);
    } else if (this.trust > 0.68 && this.valence > 0.35) {
      regime = "affectionate";
    } else if (cursorPos && this.arousal > 0.22 && !toolFeared) {
      regime = "curious";
    }
    // Reflect server reflex mode on the face when client mind is otherwise calm
    if (this._serverMood && (regime === "idle" || regime === "curious")) {
      const sm = this._serverMood.mode;
      if (sm === "brace") {
        regime = "brace";
      } else if (sm === "cower" || sm === "curl") {
        regime = "cower";
      } else if (sm === "affectionate" && this.trust > 0.58) {
        regime = "affectionate";
      }
    }
    this.regime = regime;

    // 7. Build deterministic outputs: faceRequest, gazeTarget, bracingIntent
    let stateOverride = null;
    const expressionBias = {
      browFurrow: 0,
      mouthCurve: clamp(this.valence * 0.45, -0.45, 0.45),
      cheekBlush: clamp(Math.max(0, this.valence) * this.trust * 0.5, 0, 0.5),
      upperLid: clamp(this.fatigue * 0.45, 0, 0.5),
      shiverAmp: 0,
      happyArc: 0,
      spiralMix: clamp((this.dizzy - 0.35) / 0.65, 0, 1),
    };

    const gazeTarget = {
      active: false,
      worldPos: [headPos[0], headPos[1], headPos[2] + 0.5],
      weight: 0.0,
      reason: "none",
    };

    const bracingIntent = {
      level: 0.0,
      direction: [bestDir[0], bestDir[1], bestDir[2]],
      crouchBias: 0.0,
      armGuard: 0.0,
      stiffnessBoost: 1.0,
      leanAway: [0, 0, 0],
      stun: this.stun,
      clingToHand: 0.0,
    };

    if (regime === "flinch") {
      stateOverride = MIND_FACE_STATE.FLINCH;
      expressionBias.shiverAmp = 0.35;
      bracingIntent.level = 0.65;
      bracingIntent.stiffnessBoost = 1.45;
    } else if (regime === "brace") {
      stateOverride = MIND_FACE_STATE.LEAN;
      expressionBias.browFurrow = -0.35 * bestLooming;
      expressionBias.shiverAmp = 0.25 * bestLooming;
      gazeTarget.active = true;
      gazeTarget.worldPos = [bestPos[0], bestPos[1], bestPos[2]];
      gazeTarget.weight = 1.0;
      gazeTarget.reason = "threat";
      bracingIntent.level = clamp(bestLooming, 0.4, 1.0);
      bracingIntent.crouchBias = 0.75 * bestLooming;
      bracingIntent.armGuard = 0.9 * bestLooming;
      bracingIntent.stiffnessBoost = 1.0 + 1.15 * bestLooming; // up to 2.15x core co-contraction
    } else if (regime === "dizzy") {
      stateOverride = MIND_FACE_STATE.DAZED;
      expressionBias.spiralMix = clamp(this.dizzy, 0.55, 1.0);
      bracingIntent.stun = Math.max(bracingIntent.stun, 0.45 * this.dizzy);
    } else if (regime === "cower") {
      stateOverride = MIND_FACE_STATE.LEAN;
      expressionBias.browFurrow = -0.5;
      expressionBias.mouthCurve = -0.55;
      expressionBias.shiverAmp = 0.35 * activeToolThreat;
      // Lean & glance away from the feared tool
      const src = cursorPos || [headPos[0] + 0.3, headPos[1] + 0.1, headPos[2] + 0.4];
      const ax = headPos[0] - src[0];
      const az = headPos[2] - src[2];
      const al = Math.hypot(ax, az) || 1;
      bracingIntent.leanAway = [(ax / al) * activeToolThreat, 0, (az / al) * activeToolThreat];
      bracingIntent.crouchBias = 0.45 * activeToolThreat;
      bracingIntent.stiffnessBoost = 1.0 + 0.45 * activeToolThreat;
      gazeTarget.active = true;
      gazeTarget.worldPos = [headPos[0] + (ax / al) * 0.6, headPos[1] - 0.15, headPos[2] + (az / al) * 0.6];
      gazeTarget.weight = 0.85;
      gazeTarget.reason = "avert";
    } else if (regime === "sulk") {
      stateOverride = MIND_FACE_STATE.IDLE;
      expressionBias.browFurrow = 0.42;
      expressionBias.mouthCurve = -0.62;
      expressionBias.upperLid = Math.max(expressionBias.upperLid, 0.35);
      // Subtly look down and away when sulking
      gazeTarget.active = true;
      gazeTarget.worldPos = [headPos[0] - 0.35, headPos[1] - 0.25, headPos[2] + 0.35];
      gazeTarget.weight = 0.7;
      gazeTarget.reason = "avert";
    } else if (regime === "forgiving") {
      stateOverride = MIND_FACE_STATE.HAPPY;
      expressionBias.happyArc = 0.75;
      expressionBias.mouthCurve = 0.7;
      expressionBias.cheekBlush = 0.65;
    } else if (regime === "exhausted") {
      stateOverride = MIND_FACE_STATE.LIMP;
      expressionBias.upperLid = 0.72;
      expressionBias.mouthCurve = -0.25;
      bracingIntent.stiffnessBoost = 0.75;
    } else if (regime === "affectionate") {
      stateOverride = MIND_FACE_STATE.HAPPY;
      expressionBias.happyArc = clamp((this.valence - 0.3) * 1.4, 0.3, 0.95);
      expressionBias.mouthCurve = 0.78;
      expressionBias.cheekBlush = 0.72;
      bracingIntent.clingToHand = isGrabbed ? 0.85 : 0.35;
      if (cursorPos) {
        gazeTarget.active = true;
        gazeTarget.worldPos = [cursorPos[0], cursorPos[1], cursorPos[2]];
        gazeTarget.weight = 0.9;
        gazeTarget.reason = "pet";
      }
    } else if (regime === "curious" && cursorPos) {
      stateOverride = MIND_FACE_STATE.LOOK;
      gazeTarget.active = true;
      gazeTarget.worldPos = [cursorPos[0], cursorPos[1], cursorPos[2]];
      gazeTarget.weight = 0.9;
      gazeTarget.reason = "curious";
    }

    // Tiny deterministic curiosity micro-glance when idle & healthy
    const idlePulse = this._rand();
    if (regime === "idle" && !gazeTarget.active && idlePulse > 0.985) {
      gazeTarget.active = true;
      gazeTarget.worldPos = [headPos[0] + (idlePulse - 0.9925) * 40, headPos[1] + 0.05, headPos[2] + 0.6];
      gazeTarget.weight = 0.35;
      gazeTarget.reason = "curious";
    }

    return {
      regime,
      state: {
        arousal: this.arousal,
        valence: this.valence,
        trust: this.trust,
        fatigue: this.fatigue,
        dizzy: this.dizzy,
        stun: this.stun,
        injury: this.injury,
        looming: this.looming,
        tauSec: this.loomingTau,
        sulkTimer: this.sulkTimer,
        activeToolThreat,
      },
      faceRequest: {
        stateOverride,
        expressionBias,
        anticipationLevel: bestLooming,
        anticipationDir: [bestDir[0], bestDir[1], bestDir[2]],
      },
      gazeTarget,
      voiceTriggers,
      bracingIntent,
    };
  }
}
