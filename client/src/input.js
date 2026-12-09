/**
 * Local camera & game pointer input controller (§3.1).
 *
 * - Left button = act (bit 0)
 * - Right button = cancel (bit 1)
 * - Middle-drag or Alt+left-drag = orbit camera (local only, never sent)
 * - Shift+middle-drag = pan camera (local only)
 * - Wheel while acting = adjust depth_offset along cam_forward (reset to 0 on press)
 * - Wheel while not acting = zoom camera locally
 * - Window blur / lostpointercapture = immediately send buttons = 0
 */

import { BODY_FLAG, BTN, MARKER_KIND, MOD, PROP_FLAG } from "./protocol.js";
import {
  computeSlingshotLaunch,
  slingshotPxScale,
  createTwoFingerSession,
  decidePointerDownMode,
  decidePointerUpOutcome,
  decideSecondFingerAction,
  findNearestNailMarker,
  isEmptyDoubleTap,
  isQuickTap,
  stepTwoFingerSession,
  traceBallisticHitOnBoop,
  chargeRingStyle,
  AIM_SPEED_NUMBERS,
  boostPastSane,
  getThrowLimits,
  throwDanger,
  throwDangerStyle,
  trembleOffset,
  PROP_FLIGHT,
  PROP_SIZE_STORAGE_KEY,
  boopOffset,
  clampAimToRoom,
  clampPropSize,
  isPropTool,
  parsePropSizes,
  pickWithLag,
  pressLagShifts,
  PRESS_LAG_MS,
  propSizeLimits,
  propSpec,
  solveAimVelocity,
  stepPropSize,
} from "./controls_logic.js";
import { PseudoHapticsController } from "./pseudo_haptics.js";
import {
  PROP_THROW_SPEEDS,
  computeBallisticArc,
  computeCameraSideSpawnPoint,
  computeTapThrowVelocity,
  computeTouchFlickVelocity,
  computeTouchPickRadiusPx,
  pickNearestTouchVertex,
} from "./touch_haptics.js";

const BODY_PICK_TOOLS = new Set([0, 1, 2, 3, 4, 5, 12, 13, 16]);
const PROP_THROW_TOOLS = new Set([3, 4, 5]);

function readStorage(key) {
  try {
    return window.localStorage?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function writeStorage(key, value) {
  try {
    window.localStorage?.setItem(key, value);
  } catch {
    /* a private window: the size lasts until the page closes */
  }
}

/** The keys of his acts (server/range_acts.py): held. */
const ACT_KEYS = Object.freeze({ KeyA: "curl", KeyS: "brace" });

export class InputController {
  /**
   * @param {{
   *   canvas: HTMLCanvasElement,
   *   scene: import("./scene.js").StudioScene,
   *   state: import("./state.js").ClientState,
   *   connection: import("./connection.js").ConnectionManager,
   *   onShortcut?: (action: string, arg?: any) => void,
   * }} opts
   */
  constructor(opts) {
    this.canvas = opts.canvas;
    this.scene = opts.scene;
    this.state = opts.state;
    this.connection = opts.connection;
    this.onShortcut = opts.onShortcut || null;
    this.onUserGesture = opts.onUserGesture || null;
    this.onGuideAction = opts.onGuideAction || null;
    this.onCameraReset = opts.onCameraReset || null;

    this.activeTool = 0; // grab (Hand)
    this._wireTool = 0;
    this.touchOrbitEnabled = Boolean(opts.touchOrbitEnabled);
    this.buttons = 0;
    this.modifiers = 0;
    this.depthOffset = 0;
    this.pointerInside = false;
    this.lastClientX = window.innerWidth * 0.5;
    this.lastClientY = window.innerHeight * 0.5;
    this.activePointerId = null;
    this._activePointerType = "mouse";

    // Native multi-touch state: second finger NEVER breaks an already-held active grab;
    // simultaneous two-finger pinch zooms (zero orbit/pan) and two-finger drag pans (zero zoom/orbit).
    /** @type {Map<number, { x: number, y: number, startX: number, startY: number, downMs: number, maxMovePx: number, consumedByCamera?: boolean }>} */
    this._activeTouches = new Map();
    /** @type {ReturnType<typeof createTwoFingerSession> | null} */
    this._pinchGesture = null;
    this._touchPickedBody = false;
    this._pendingPickVertex = 0xffffffff;
    this._pendingPickEpoch = 0;
    /** @type {Array<{ tMs: number, x: number, y: number }>} */
    this._touchTrail = [];
    /** @type {null | { downMode: string, downMs: number, startX: number, startY: number, maxMovePx: number, tapPickVertex: number, tapPickEpoch: number, nailTarget: number[] | null, dragReported: boolean, lastSlapMs: number, isTouch: boolean }} */
    this._gesture = null;
    /** @type {{ tMs: number, x: number, y: number } | null} */
    this._lastEmptyTap = null;
    this.hasUserGesture = false;

    // Held-prop aim-arc tracking & slingshot throw state (Ball=3 / Crate=4 / Bowling=5)
    /** @type {Array<{ tMs: number, pos: [number, number, number] }>} */
    this._heldPropTrail = [];
    // Where Boop was drawn on the screen in the last moments: a mouse press on a moving Boop
    // that lands where he was a moment before counts as a press on him (`_pressPick`).
    /** @type {Array<{ tMs: number, x: number, y: number }>} */
    this._boopScreenTrail = [];
    /** @type {[number, number, number] | null} */
    this._heldPropStartPos = null;
    this._acts = new Set(); // Boop's acts whose key is down now (the room: _actKeyDown)
    this._airDown = false; // the air key (D) is down: Boop puffs up (server/body2_air.py)
    this._heldPropMaxDrag = 0;
    this._heldPropIdSeen = -1;
    this._slingshot = null;
    this._lastSlingshotThrow = null;
    // The size of each thrown prop (tool id -> size), set by the player and kept in localStorage
    this.propSizes = parsePropSizes(readStorage(PROP_SIZE_STORAGE_KEY));
    /** @type {null | ((toolId: number, size: number) => void)} */
    this.onPropSizeChange = null;
    /** @type {null | (() => any[])} the room's pieces as a prop's flight sees them (room_build.js) */
    this.flightPiecesFn = null;
    this._strike = null;
    this._strikeFlash = null;
    this._batTrail = [];
    this._blastFlash = null;

    // Local camera drag state
    this.camDragMode = null; // null | "orbit" | "pan" | "pinch"
    this.camLastX = 0;
    this.camLastY = 0;

    // C1 Pseudo-haptics controller (default on; exact 1.0x pass-through when disabled)
    this.pseudoHaptics = new PseudoHapticsController({ enabled: true, intensity: 1.0 });
    this._virtualClientX = this.lastClientX;
    this._virtualClientY = this.lastClientY;
    this._lastMoveMs = performance.now();
    this._lastHapticOut = null;

    // Live body stiffness ratio estimator for active grab (from grab marker spring vs travel)
    this._grabStartPoint = null;
    this._grabStartTarget = null;
    this._grabStiffnessRatio = 1.0;

    // Last cursor world position & velocity (for BoopMind pet/looming cues)
    this.lastCursorWorldPos = null;
    this.lastCursorVel = [0, 0, 0];
    this._lastCursorTimeMs = 0;

    // Pointer-to-grab latency measurement (board issue 8: keep latency minimal)
    this._rafCounter = 0;
    this._pendingGrabProbe = null;
    /** @type {Array<{ ms: number, simFrames: number, rafFrames: number }>} */
    this.grabLatencySamples = [];

    this._bindEvents();
  }

  /** @param {boolean} on */
  setPseudoHapticsEnabled(on) {
    this.pseudoHaptics.setEnabled(Boolean(on));
    if (!this.pseudoHaptics.enabled) {
      this._virtualClientX = this.lastClientX;
      this._virtualClientY = this.lastClientY;
    }
  }

  /** Notify pseudo-haptics when EVENT_TYPE.TEAR arrives during/right after a grab. */
  onTearEvent(ev) {
    if (!this.pseudoHaptics.enabled) return;
    const preset = this.state.currSnap?.bodies?.[0]?.preset ?? 1;
    const strength = ev && Number.isFinite(ev.magnitude) ? Math.min(1.4, Math.max(0.5, 0.8 + ev.magnitude * 35)) : 1.0;
    this.pseudoHaptics.onTear({ preset, strength });
  }

  /**
   * Observe each rendered frame to resolve pending pointer-to-grab latency probes
   * and advance any active tear-snap recoil smoothly between pointer events.
   * @param {any} frame
   * @param {number} nowMs
   */
  observeFrame(frame, nowMs) {
    this._rafCounter++;
    this._recordBoopScreen(nowMs);
    if (frame && (this.buttons & BTN.ACT) && PROP_THROW_TOOLS.has(this.activeTool)) {
      const heldProp = (frame.props || []).find((p) => (p.flags & PROP_FLAG.HELD) !== 0);
      if (heldProp) {
        if (heldProp.prop !== this._heldPropIdSeen) {
          this._heldPropIdSeen = heldProp.prop;
          this._heldPropStartPos = [heldProp.pos[0], heldProp.pos[1], heldProp.pos[2]];
          this._heldPropMaxDrag = 0;
          this._heldPropTrail.length = 0;
        }
        const hp = [heldProp.pos[0], heldProp.pos[1], heldProp.pos[2]];
        if (this._heldPropStartPos) {
          const d = Math.hypot(
            hp[0] - this._heldPropStartPos[0],
            hp[1] - this._heldPropStartPos[1],
            hp[2] - this._heldPropStartPos[2]
          );
          if (d > this._heldPropMaxDrag) this._heldPropMaxDrag = d;
        }
        this._heldPropTrail.push({ tMs: nowMs, pos: hp });
        while (this._heldPropTrail.length > 8) this._heldPropTrail.shift();
      }
    } else if (this._heldPropIdSeen !== -1) {
      this._heldPropIdSeen = -1;
      this._heldPropStartPos = null;
      this._heldPropMaxDrag = 0;
      this._heldPropTrail.length = 0;
    }

    if (this._pendingGrabProbe && frame) {
      const hasGrabMarker = Boolean(
        frame.markers && frame.markers.some((m) => m.kind === MARKER_KIND.GRAB)
      );
      const hasGrabFlag = Boolean(
        frame.bodies && frame.bodies.some((b) => (b.flags & BODY_FLAG.GRABBED) !== 0)
      );
      if (hasGrabMarker || hasGrabFlag) {
        const p = this._pendingGrabProbe;
        this.grabLatencySamples.push({
          ms: Math.max(0, nowMs - p.pressMs),
          simFrames: Math.max(0, (frame.frame ?? this.state.drawnFrame) - p.pressFrame),
          rafFrames: Math.max(0, this._rafCounter - p.pressRaf),
        });
        if (this.grabLatencySamples.length > 100) this.grabLatencySamples.shift();
        this._pendingGrabProbe = null;
      } else if (nowMs - this._pendingGrabProbe.pressMs > 1200 || !(this.buttons & BTN.ACT)) {
        this._pendingGrabProbe = null;
      }
    }
  }

  getGrabLatencyStats() {
    const n = this.grabLatencySamples.length;
    if (n === 0) {
      return { samples: 0, p50Ms: 0, p95Ms: 0, p50SimFrames: 0, p95SimFrames: 0, p50RafFrames: 0 };
    }
    const pick = (arr, q) => {
      const s = arr.slice().sort((a, b) => a - b);
      return s[Math.min(s.length - 1, Math.max(0, Math.floor((s.length - 1) * q)))];
    };
    const ms = this.grabLatencySamples.map((e) => e.ms);
    const sim = this.grabLatencySamples.map((e) => e.simFrames);
    const raf = this.grabLatencySamples.map((e) => e.rafFrames);
    return {
      samples: n,
      p50Ms: Number(pick(ms, 0.5).toFixed(2)),
      p95Ms: Number(pick(ms, 0.95).toFixed(2)),
      p50SimFrames: pick(sim, 0.5),
      p95SimFrames: pick(sim, 0.95),
      p50RafFrames: pick(raf, 0.5),
    };
  }

  _sampleLocalFrostGlue(point3) {
    const vattr = this.state.vattr;
    const pos = this.state.interpPos || this.state.currSnap?.pos;
    const nVerts = this.state.nVerts;
    if (!vattr || !pos || !point3 || nVerts <= 0) return { frost: 0, glue: 0 };
    const px = point3[0];
    const py = point3[1];
    const pz = point3[2];
    let bestIdx = 0;
    let bestD2 = Infinity;
    const stride = nVerts > 1024 ? 4 : 1;
    for (let i = 0; i < nVerts; i += stride) {
      const o = i * 3;
      const dx = pos[o] - px;
      const dy = pos[o + 1] - py;
      const dz = pos[o + 2] - pz;
      const d2 = dx * dx + dy * dy + dz * dz;
      if (d2 < bestD2) {
        bestD2 = d2;
        bestIdx = i;
      }
    }
    return {
      frost: vattr[bestIdx * 4] / 255.0,
      glue: vattr[bestIdx * 4 + 2] / 255.0,
    };
  }

  /** @param {number} toolId */
  setTool(toolId) {
    if (this._slingshot && toolId !== this._slingshot.toolId) {
      this._cancelSlingshot();
    }
    if (this._strike && toolId !== 1) {
      this._endStrike(true);
    }
    this.activeTool = toolId;
    if (!(this.buttons & BTN.ACT)) {
      this._wireTool = toolId;
    }
    this._updateLocalCursor();
  }

  /** @param {boolean} on */
  setTouchOrbitEnabled(on) {
    this.touchOrbitEnabled = Boolean(on);
  }

  /** Boop's centre on the screen as he is drawn now, or null. */
  _boopScreenCentre() {
    const pos = this.scene.surfaceBuffers?.weldedPos || this.state.interpPos || this.state.currSnap?.pos;
    if (!pos || !(this.state.nVerts > 0) || typeof this.scene.projectToScreen !== "function") return null;
    const c = this._getPrimaryBoopCenter();
    const p = this.scene.projectToScreen(c[0], c[1], c[2]);
    return p && Number.isFinite(p.x) && Number.isFinite(p.y) ? [p.x, p.y] : null;
  }

  _recordBoopScreen(nowMs) {
    const c = this._boopScreenCentre();
    const tr = this._boopScreenTrail;
    if (!c) {
      tr.length = 0;
      return;
    }
    tr.push({ tMs: nowMs, x: c[0], y: c[1] });
    while (tr.length > 2 && nowMs - tr[0].tMs > PRESS_LAG_MS + 60) tr.shift();
  }

  /**
   * The pick of a mouse press, with the moves of a moving Boop: a press within `tolPx` of
   * Boop as he is drawn now, or of Boop as he was drawn up to PRESS_LAG_MS before, picks the
   * same place of him now. The result has `lagMs` (0 for a press on him as he is now).
   */
  _pressPick(clientX, clientY, tolPx) {
    const now = this._boopScreenCentre();
    const shifts = pressLagShifts(this._boopScreenTrail, performance.now(), now);
    return pickWithLag((x, y) => this._computeForgivingTouchPick(x, y), clientX, clientY, tolPx, shifts);
  }

  _getPrimaryBoopCenter() {
    const pos = this.scene.surfaceBuffers?.weldedPos || this.state.interpPos || this.state.currSnap?.pos;
    const nVerts = this.state.nVerts || 0;
    if (pos && nVerts > 0) {
      const stride = Math.max(1, Math.floor(nVerts / 120));
      let sx = 0, sy = 0, sz = 0, cnt = 0;
      for (let i = 0; i < nVerts; i += stride) {
        const o = i * 3;
        sx += pos[o];
        sy += pos[o + 1];
        sz += pos[o + 2];
        cnt++;
      }
      if (cnt > 0) return [sx / cnt, sy / cnt, sz / cnt];
    }
    return this._viewTarget();
  }

  /** The centre of the view (the look target plus the side scroll of a larger room). */
  _viewTarget() {
    const sc = this.scene;
    if (typeof sc.viewTarget === "function") return sc.viewTarget();
    return [sc.camTarget.x, sc.camTarget.y, sc.camTarget.z];
  }

  _beginSlingshot(clientX, clientY, isTouch) {
    const toolId = this.activeTool;
    const kind = toolId - 3;
    const spec = this._propSpecNow(toolId);
    const propR = spec.radius;
    const roomMin = this.scene.roomMin || [-1.2, 0.0, -0.8];
    const roomMax = this.scene.roomMax || [1.2, 1.5, 0.8];
    const ray = this.scene.getRayFromClientPoint(clientX, clientY);
    const pick = isTouch ? this._computeForgivingTouchPick(clientX, clientY) : this._pressPick(clientX, clientY, 24);
    const surfPos = this.scene.surfaceBuffers?.weldedPos || this.state.interpPos;
    const pressedOnBoop = Boolean(
      pick && surfPos && pick.vertex * 3 + 2 < surfPos.length && (isTouch || pick.distPx <= 24)
    );
    let aimWorld;
    let startWorld;
    if (pressedOnBoop) {
      const o = pick.vertex * 3;
      aimWorld = [surfPos[o], surfPos[o + 1], surfPos[o + 2]];
      startWorld = aimWorld.slice();
    } else {
      const boopCenter = this._getPrimaryBoopCenter();
      startWorld = this.scene.intersectViewPlane(ray, boopCenter, 0) || [0, 0.4, 0];
      aimWorld = startWorld.slice();
    }
    const camSideStart = computeCameraSideSpawnPoint(
      ray.origin,
      ray.dir,
      aimWorld,
      propR,
      roomMin,
      roomMax
    );
    this._slingshot = {
      toolId,
      kind,
      pressX: clientX,
      pressY: clientY,
      curX: clientX,
      curY: clientY,
      maxPullPx: 0,
      pressedOnBoop,
      startWorld,
      camSideStart,
      aimWorld,
      // The aimed part of Boop: the aim follows it while the player pulls (Boop may move)
      aimVertex: pressedOnBoop ? pick.vertex : -1,
      aimEpoch: this.state.topoEpoch,
      aimTarget: null,
      propRadius: propR,
      spec,
      isTouch,
      launch: null,
      trace: null,
    };
    this._updateSlingshot(clientX, clientY);
  }

  _updateSlingshot(clientX, clientY) {
    const sl = this._slingshot;
    if (!sl) return null;
    sl.curX = clientX;
    sl.curY = clientY;
    const pull = Math.hypot(sl.pressX - clientX, sl.pressY - clientY);
    if (pull > sl.maxPullPx) sl.maxPullPx = pull;

    const snap = this.state.currSnap;
    const grav = snap?.gravity || [0, -9.81, 0];
    const roomMin = this.scene.roomMin || [-1.2, 0.0, -0.8];
    const roomMax = this.scene.roomMax || [1.2, 1.5, 0.8];
    const basis = this.scene.getCameraBasis();
    const surfNow = this.scene.surfaceBuffers?.weldedPos || this.state.interpPos || snap?.pos;
    if (sl.aimVertex >= 0 && surfNow && sl.aimVertex * 3 + 2 < surfNow.length) {
      const o = sl.aimVertex * 3;
      sl.aimWorld = [surfNow[o], surfNow[o + 1], surfNow[o + 2]];
    }
    const flight = this._flightParams();
    const motion = this._boopMotion(grav, roomMin);
    const spec = sl.spec;
    // The aim at the part of Boop: the server's path (gravity, drag, fans) to where that part
    // will be when the prop gets there.
    const aimSolver = (start, aim, speed, maxSpeed) => {
      let target = aim;
      let r = null;
      for (let i = 0; i < 3; i++) {
        r = solveAimVelocity({
          startPos: start,
          // The prop's centre stays a radius from the floor and the walls (a foot on the floor)
          aim: clampAimToRoom(target, roomMin, roomMax, spec.radius),
          speed,
          gravity: grav,
          maxSpeed,
          propMass: spec.mass,
          dt: flight.dt,
          drag: flight.drag,
          pieces: flight.pieces,
        });
        if (!motion) break;
        const off = boopOffset(motion, r.t);
        target = [aim[0] + off[0], aim[1] + off[1], aim[2] + off[2]];
      }
      sl.aimTarget = target;
      return r;
    };

    const launch = computeSlingshotLaunch({
      toolId: sl.toolId,
      pressX: sl.pressX,
      pressY: sl.pressY,
      curX: sl.curX,
      curY: sl.curY,
      maxPullPx: sl.maxPullPx,
      pressedOnBoop: sl.pressedOnBoop,
      startWorld: sl.startWorld,
      camSideStart: sl.camSideStart,
      aimWorld: sl.aimWorld,
      camRight: basis.right,
      camUp: basis.up,
      gravity: grav,
      roomMin,
      roomMax,
      propRadius: sl.propRadius,
      chargedThrow: this.state.hello?.charged_throw || null,
      pxScale: this._slingshotPxScale(),
      aimSolver: sl.aimVertex >= 0 ? aimSolver : null,
    });
    sl.launch = launch;

    if (!launch.cancelled) {
      const surfPos = this.scene.surfaceBuffers?.weldedPos || this.state.interpPos || snap?.pos;
      const nVerts = this.state.nVerts || 0;
      sl.trace = traceBallisticHitOnBoop({
        startPos: launch.startPos,
        vel: launch.vel,
        gravity: grav,
        roomMin,
        roomMax,
        propRadius: spec.hitRadius,
        propMass: spec.mass,
        surfPos,
        nVerts,
        maxTime: 0.65,
        dt: flight.dt,
        drag: flight.drag,
        pieces: flight.pieces,
        boopVel: motion?.vel || null,
        boopAcc: motion?.acc || null,
        floorGap: motion?.floorGap ?? Infinity,
        lead: motion?.lead || 0,
      });
      if (this.scene.setThrowPreview) {
        this.scene.setThrowPreview(sl.kind, launch.startPos, true, spec.size);
      }
    } else {
      sl.trace = null;
      if (this.scene.setThrowPreview) {
        this.scene.setThrowPreview(sl.kind, null, false);
      }
    }
    return launch;
  }

  _cancelSlingshot() {
    if (!this._slingshot) return;
    if (this.scene.setThrowPreview) {
      this.scene.setThrowPreview(this._slingshot.kind, null, false);
    }
    this._slingshot = null;
  }

  _finishSlingshot(clientX, clientY, isCancel) {
    const sl = this._slingshot;
    if (!sl) return false;
    const launch = this._updateSlingshot(clientX, clientY);
    this._cancelSlingshot();
    if (isCancel || !launch || launch.cancelled) return true;
    const cmd = {
      cmd: "throw_prop",
      kind: sl.kind,
      pos: launch.startPos,
      vel: launch.vel,
    };
    if (Math.abs(sl.spec.size - 1) > 1e-6) cmd.size = sl.spec.size;
    if (sl.aimVertex >= 0 && launch.mode !== "side_slingshot" && Number.isFinite(launch.aimT) && launch.aimT > 0) {
      // The server moves the aim by where this part of Boop really is (docs/PROTOCOL.md section 8.5)
      cmd.aim = {
        vertex: sl.aimVertex,
        epoch: sl.aimEpoch,
        target: (sl.aimTarget || launch.aimWorld).slice(),
        t: launch.aimT,
      };
    }
    this.connection.sendCommand(cmd);
    this._lastSlingshotThrow = {
      kind: sl.kind,
      mode: launch.mode,
      charge: launch.charge,
      speed: launch.speed,
      displayedSpeed: Math.round(launch.speed),
      startPos: launch.startPos.slice(),
      vel: launch.vel.slice(),
      hitBoop: Boolean(sl.trace?.hitBoop),
      size: sl.spec.size,
      aim: cmd.aim ? { ...cmd.aim, target: cmd.aim.target.slice() } : null,
      tMs: performance.now(),
    };
    return true;
  }

  /** The size of the prop that a prop tool throws now (1 for other tools). */
  propSize(toolId = this.activeTool) {
    if (!isPropTool(toolId)) return 1;
    return clampPropSize(this.propSizes[toolId] ?? 1, toolId, this.state.hello?.charged_throw || null);
  }

  /** Set the size of a prop tool's prop; the page keeps it. */
  setPropSize(toolId, size) {
    if (!isPropTool(toolId)) return;
    const s = Math.round(clampPropSize(size, toolId, this.state.hello?.charged_throw || null) * 100) / 100;
    if (this.propSizes[toolId] === s) return;
    this.propSizes[toolId] = s;
    writeStorage(PROP_SIZE_STORAGE_KEY, JSON.stringify(this.propSizes));
    if (this.onPropSizeChange) this.onPropSizeChange(toolId, s);
  }

  /** One step of [ (dir -1) or ] (dir +1) for the active prop tool. True if it was a prop tool. */
  stepPropSize(dir) {
    const t = this.activeTool;
    if (!isPropTool(t)) return false;
    const lim = propSizeLimits(t, this.state.hello?.charged_throw || null);
    this.setPropSize(t, stepPropSize(this.propSize(t), dir, lim));
    return true;
  }

  _propSpecNow(toolId = this.activeTool) {
    return propSpec(toolId, this.propSize(toolId), this.state.hello?.charged_throw || null);
  }

  /** The numbers of a prop's flight on the server: HELLO.dt, the drag, and the room's pieces. */
  _flightParams() {
    const hello = this.state.hello;
    const dt = Number(hello?.dt) > 0 ? Number(hello.dt) : PROP_FLIGHT.dt;
    const d = Number(hello?.charged_throw?.flight?.drag);
    const drag = d > 0 && d <= 1 ? d : PROP_FLIGHT.drag;
    let pieces = null;
    if (typeof this.flightPiecesFn === "function") {
      try {
        pieces = this.flightPiecesFn();
      } catch {
        pieces = null;
      }
    }
    return { dt, drag, pieces };
  }

  /**
   * How Boop moves now, from the last two snapshots: his velocity, gravity if he is in the
   * air, the gap under him, and how far the drawn Boop is behind the server's Boop (the
   * interpolation, plus one tick for the command to arrive). Null when he is still.
   */
  _boopMotion(gravity, roomMin) {
    const a = this.state.prevSnap;
    const b = this.state.currSnap;
    const n = this.state.nVerts || 0;
    if (!a || !b || !n || a.n_verts !== b.n_verts || !a.pos || !b.pos) return null;
    const span = Number(b.server_time) - Number(a.server_time);
    if (!(span > 1e-4 && span < 0.5)) return null;
    const bodyOf = this.state.body;
    let sx = 0;
    let sy = 0;
    let sz = 0;
    let cnt = 0;
    let minY = Infinity;
    const drawn = this.scene.surfaceBuffers?.weldedPos || this.state.interpPos || b.pos;
    for (let i = 0; i < n; i++) {
      if (bodyOf && bodyOf[i] !== 0) continue;
      const o = i * 3;
      sx += b.pos[o] - a.pos[o];
      sy += b.pos[o + 1] - a.pos[o + 1];
      sz += b.pos[o + 2] - a.pos[o + 2];
      if (drawn[o + 1] < minY) minY = drawn[o + 1];
      cnt++;
    }
    if (!cnt) return null;
    const vel = [sx / cnt / span, sy / cnt / span, sz / cnt / span];
    if (Math.hypot(vel[0], vel[1], vel[2]) < 0.05) return null;
    const floorY = (roomMin || [0, 0, 0])[1];
    const floorGap = Math.max(0, minY - floorY);
    const airborne = floorGap > 0.03;
    const tickS = Number(this.state.hello?.tick_hz) > 0 ? 1 / Number(this.state.hello.tick_hz) : 1 / 60;
    const elapsed = Math.max(0, (performance.now() - (b.recvMs || 0)) * 0.001);
    const behind = Math.max(0, span - elapsed);
    return {
      vel,
      acc: airborne ? [gravity[0], gravity[1], gravity[2]] : null,
      floorGap: airborne ? floorGap : 0,
      lead: behind + tickS,
    };
  }

  getSlingshotState() {
    const sl = this._slingshot;
    if (!sl || !sl.launch) {
      return {
        active: false,
        lastThrow: this._lastSlingshotThrow ? { ...this._lastSlingshotThrow } : null,
      };
    }
    return {
      active: true,
      toolId: sl.toolId,
      kind: sl.kind,
      mode: sl.launch.mode,
      cancelled: sl.launch.cancelled,
      charge: sl.launch.charge,
      speed: sl.launch.speed,
      displayedSpeed: Math.round(sl.launch.speed),
      pullPx: sl.launch.pullPx,
      startPos: sl.launch.startPos.slice(),
      vel: sl.launch.vel.slice(),
      hitBoop: Boolean(sl.trace?.hitBoop),
      hitPoint: sl.trace?.hitPoint ? sl.trace.hitPoint.slice() : null,
      lastThrow: this._lastSlingshotThrow ? { ...this._lastSlingshotThrow } : null,
    };
  }

  _beginStrike(clientX, clientY, isTouch, pick) {
    const nowMs = performance.now();
    this._wireTool = 1;
    const boopCenter = this._getPrimaryBoopCenter();
    const ray = this.scene.getRayFromClientPoint(clientX, clientY);
    const w0 = this.scene.intersectViewPlane(ray, boopCenter, 0) || boopCenter;
    this._strike = {
      startX: clientX,
      startY: clientY,
      curX: clientX,
      curY: clientY,
      downMs: nowMs,
      maxMovePx: 0,
      trail: [{ tMs: nowMs, x: clientX, y: clientY, w: w0 }],
      vel2d: [0, 0],
      vel3d: [0, 0, 0],
      speedWorld: 0,
      startedOnBoop: Boolean(pick),
      tapPickVertex: pick ? pick.vertex : 0xffffffff,
      tapPickEpoch: this.state.topoEpoch,
      actStarted: !pick,
      isTouch,
    };
    if (this.scene.setStrikePreview) {
      this.scene.setStrikePreview(w0, [0, 0, 0], true);
    }
    if (!pick) {
      this.buttons |= BTN.ACT;
      this._sendNow();
    } else {
      // Send hover input at start point so server's pointer_hist anchors at press position
      this.buttons &= ~BTN.ACT;
      this._sendNow();
    }
  }

  _updateStrike(clientX, clientY, sampleMs) {
    const st = this._strike;
    if (!st) return;
    st.curX = clientX;
    st.curY = clientY;
    const moveD = Math.hypot(clientX - st.startX, clientY - st.startY);
    if (moveD > st.maxMovePx) st.maxMovePx = moveD;
    const boopCenter = this._getPrimaryBoopCenter();
    const ray = this.scene.getRayFromClientPoint(clientX, clientY);
    const wNow = this.scene.intersectViewPlane(ray, boopCenter, 0) || boopCenter;
    st.trail.push({ tMs: sampleMs, x: clientX, y: clientY, w: wNow });
    while (st.trail.length > 10 || (st.trail.length > 2 && sampleMs - st.trail[0].tMs > 110)) {
      st.trail.shift();
    }
    const oldest = st.trail[0];
    const dt = Math.max(0.012, (sampleMs - oldest.tMs) * 0.001);
    st.vel2d = [(clientX - oldest.x) / dt, (clientY - oldest.y) / dt];
    st.vel3d = [
      (wNow[0] - oldest.w[0]) / dt,
      (wNow[1] - oldest.w[1]) / dt,
      (wNow[2] - oldest.w[2]) / dt,
    ];
    st.speedWorld = Math.hypot(st.vel3d[0], st.vel3d[1], st.vel3d[2]);
    if (this.scene.setStrikePreview) {
      this.scene.setStrikePreview(wNow, st.vel3d, true);
    }
    if (!st.actStarted && st.maxMovePx >= 6) {
      st.actStarted = true;
      this._wireTool = 1;
      this.buttons |= BTN.ACT;
    }
    this._sendNow();
  }

  _endStrike(isCancel) {
    const st = this._strike;
    if (!st) return false;
    this._strike = null;
    if (this.scene.setStrikePreview) {
      this.scene.setStrikePreview(null, null, false);
    }
    const wasTap = !isCancel && st.maxMovePx < 12 && st.startedOnBoop;
    if (!isCancel && st.speedWorld > 0.25) {
      this._strikeFlash = {
        x: st.curX,
        y: st.curY,
        vx: st.vel2d[0],
        vy: st.vel2d[1],
        speedMps: st.speedWorld,
        tMs: performance.now(),
      };
    }
    this.buttons &= ~BTN.ACT;
    this._sendNow();
    if (wasTap) {
      this._sendToolPulseAt(1, st.startX, st.startY, st.tapPickVertex, st.tapPickEpoch);
    }
    this._wireTool = this.activeTool;
    return true;
  }

  /** Cleanly release any active grab/drag/touch (called on blur, hide, cancel). */
  releaseAll() {
    this._cancelSlingshot();
    this._endStrike(true);
    this._activeTouches.clear();
    this._pinchGesture = null;
    this._gesture = null;
    this.camDragMode = null;
    this.activePointerId = null;
    this._touchPickedBody = false;
    this._pendingPickVertex = 0xffffffff;
    this._wireTool = this.activeTool;
    this._touchTrail.length = 0;
    this._heldPropTrail.length = 0;
    this._heldPropIdSeen = -1;
    this._heldPropStartPos = null;
    this._heldPropMaxDrag = 0;
    this.pseudoHaptics.onBlur();
    this._virtualClientX = this.lastClientX;
    this._virtualClientY = this.lastClientY;
    if (this.buttons !== 0) {
      this.buttons = 0;
      this.depthOffset = 0;
      this._sendNow();
      this._updateLocalCursor();
    }
  }

  _isServerConfirmedHold() {
    if (!(this.buttons & BTN.ACT)) return false;
    const markers = this.state.interpMarkers;
    if (markers && markers.some((m) => m.kind === MARKER_KIND.GRAB)) return true;
    const snap = this.state.currSnap;
    if (snap?.bodies && snap.bodies.some((b) => (b.flags & BODY_FLAG.GRABBED) !== 0)) return true;
    if (snap?.props && snap.props.some((p) => (p.flags & PROP_FLAG.HELD) !== 0)) return true;
    return false;
  }

  _isHoldingBodyOrProp() {
    if (!(this.buttons & BTN.ACT)) return false;
    if (this._touchPickedBody) return true;
    return this._isServerConfirmedHold();
  }

  /** The scale of the slingshot pulls for this canvas (1 on a desktop screen). */
  _slingshotPxScale() {
    const rect = this.canvas?.getBoundingClientRect?.();
    return rect ? slingshotPxScale(rect.width, rect.height) : 1;
  }

  _computeForgivingTouchPick(clientX, clientY) {
    if (!BODY_PICK_TOOLS.has(this.activeTool)) return null;
    const pos = this.scene.surfaceBuffers?.weldedPos || this.state.interpPos || this.state.currSnap?.pos;
    const nVerts = this.state.nVerts;
    if (!pos || !nVerts) return null;
    const rect = this.canvas.getBoundingClientRect();
    const radiusPx = computeTouchPickRadiusPx(rect.width, rect.height);
    return pickNearestTouchVertex({
      clientX,
      clientY,
      radiusPx,
      nVerts,
      pos,
      piece: this.state.piece,
      camera: this.scene.camera,
      rect,
      projectFn: (x, y, z) => this.scene.projectToScreen(x, y, z),
    });
  }

  _getTwoTouchCentreAndDist() {
    const pts = Array.from(this._activeTouches.values());
    const cx = (pts[0].x + pts[1].x) * 0.5;
    const cy = (pts[0].y + pts[1].y) * 0.5;
    const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
    return { cx, cy, dist };
  }

  _recordTouchTrail(tMs, x, y) {
    this._touchTrail.push({ tMs, x, y });
    while (this._touchTrail.length > 8 || (this._touchTrail.length > 2 && tMs - this._touchTrail[0].tMs > 120)) {
      this._touchTrail.shift();
    }
  }

  _hasActiveNail() {
    const markers = this.state.interpMarkers || this.state.currSnap?.markers;
    if (!markers || !markers.length) return false;
    for (let i = 0; i < markers.length; i++) {
      if (markers[i]?.kind === MARKER_KIND.PIN) return true;
    }
    return false;
  }

  _findNearNail(clientX, clientY, isTouch) {
    const markers = this.state.interpMarkers || this.state.currSnap?.markers;
    if (!markers || !markers.length) return null;
    return findNearestNailMarker({
      clientX,
      clientY,
      radiusPx: isTouch ? 44 : 26,
      markers,
      projectFn: (x, y, z) => this.scene.projectToScreen(x, y, z),
    });
  }

  /**
   * Send a clean atomic press+release pulse for `toolId` at `(clientX, clientY)`
   * without ever leaving `this.buttons` stuck.
   */
  _sendToolPulseAt(toolId, clientX, clientY, pickVertex = 0xffffffff, pickEpoch = 0) {
    const ray = this.scene.getRayFromClientPoint(clientX, clientY);
    const epoch = pickVertex !== 0xffffffff ? pickEpoch : this.state.topoEpoch;
    this.connection.sendInput({
      ray_origin: ray.origin,
      ray_dir: ray.dir,
      cam_forward: ray.camForward,
      depth_offset: 0,
      buttons: BTN.ACT,
      modifiers: this.modifiers,
      tool: toolId,
      view_frame: this.state.drawnFrame,
      pick_vertex: pickVertex,
      pick_epoch: epoch,
    });
    this.connection.sendInput({
      ray_origin: ray.origin,
      ray_dir: ray.dir,
      cam_forward: ray.camForward,
      depth_offset: 0,
      buttons: 0,
      modifiers: this.modifiers,
      tool: this.activeTool,
      view_frame: this.state.drawnFrame,
      pick_vertex: 0xffffffff,
      pick_epoch: this.state.topoEpoch,
    });
  }

  _drawNailOverlayMarkers(ctx) {
    const markers = this.state.interpMarkers || this.state.currSnap?.markers;
    if (!markers || !markers.length) return;
    const isNailTool = this.activeTool === 2;
    const isDraggingNail = isNailTool && (this.buttons & BTN.ACT) !== 0;
    const rMin = this.scene.roomMin || [-1.2, 0.0, -0.8];
    const rMax = this.scene.roomMax || [1.2, 1.5, 0.8];
    const clampPt = (p, pad = 0.03) => [
      Math.max(rMin[0] + pad, Math.min(rMax[0] - pad, p[0])),
      Math.max(rMin[1] + pad, Math.min(rMax[1] - pad, p[1])),
      Math.max(rMin[2] + pad, Math.min(rMax[2] - pad, p[2])),
    ];
    const rightFlipX = rMin[0] + (rMax[0] - rMin[0]) * 0.8;
    ctx.save();
    for (let i = 0; i < markers.length; i++) {
      const m = markers[i];
      if (!m || !m.target) continue;
      // Show subtle remove "x" cue on placed Fan (kind 3) / Swirl (kind 4) when that tool is active
      if (
        (m.kind === MARKER_KIND.FAN && this.activeTool === 10) ||
        (m.kind === MARKER_KIND.VORTEX && this.activeTool === 11)
      ) {
        const pt = clampPt(m.point || m.target, m.kind === MARKER_KIND.VORTEX ? 0.1 : 0.065);
        const spE = this.scene.projectToScreen(pt[0], pt[1], pt[2]);
        if (spE && Number.isFinite(spE.x) && Number.isFinite(spE.y)) {
          const side = pt[0] > rightFlipX ? -1 : 1;
          const bx = spE.x + side * 14;
          const by = spE.y - 14;
          ctx.beginPath();
          ctx.arc(bx, by, 7, 0, Math.PI * 2);
          ctx.fillStyle = "#e11d48";
          ctx.fill();
          ctx.strokeStyle = "#ffffff";
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.moveTo(bx - 2.6, by - 2.6);
          ctx.lineTo(bx + 2.6, by + 2.6);
          ctx.moveTo(bx + 2.6, by - 2.6);
          ctx.lineTo(bx - 2.6, by + 2.6);
          ctx.stroke();
        }
        continue;
      }
      if (m.kind !== MARKER_KIND.PIN) continue;
      const pinPt = clampPt(m.target, 0.03);
      const sp = this.scene.projectToScreen(pinPt[0], pinPt[1], pinPt[2]);
      if (!sp || !Number.isFinite(sp.x) || !Number.isFinite(sp.y)) continue;
      // Draw recognizable brushed-steel nail head cap + outer ring so hung state reads as a real nail!
      const headR = 7.5;
      ctx.beginPath();
      ctx.arc(sp.x, sp.y, headR, 0, Math.PI * 2);
      ctx.fillStyle = "#cbd5e1";
      ctx.fill();
      ctx.strokeStyle = "#334155";
      ctx.lineWidth = 1.8;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(sp.x - 2.2, sp.y - 2.2, 2.3, 0, Math.PI * 2);
      ctx.fillStyle = "#ffffff";
      ctx.fill();

      const r = isNailTool ? 15 : 12;
      ctx.beginPath();
      ctx.arc(sp.x, sp.y, r, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.92)";
      ctx.lineWidth = 3.2;
      ctx.setLineDash([5, 4]);
      ctx.stroke();
      ctx.strokeStyle = "#e11d48";
      ctx.lineWidth = 1.8;
      ctx.stroke();
      ctx.setLineDash([]);
      if (isNailTool && !isDraggingNail) {
        // Subtle "x" badge beside placed nails (hidden while still dragging!) so players know tapping removes it
        const side = pinPt[0] > rightFlipX ? -1 : 1;
        const bx = sp.x + side * r * 0.78;
        const by = sp.y - r * 0.78;
        ctx.beginPath();
        ctx.arc(bx, by, 6.5, 0, Math.PI * 2);
        ctx.fillStyle = "#e11d48";
        ctx.fill();
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.moveTo(bx - 2.6, by - 2.6);
        ctx.lineTo(bx + 2.6, by + 2.6);
        ctx.moveTo(bx + 2.6, by - 2.6);
        ctx.lineTo(bx - 2.6, by + 2.6);
        ctx.stroke();
      }
    }
    ctx.restore();
  }

  /**
   * The charge of a charged throw, as a ring that fills at the aimed point.
   * The value is the server's (marker kind 6): this draws it and decides nothing.
   * @param {CanvasRenderingContext2D} ctx
   */
  _drawChargeRing(ctx) {
    const markers = this.state.interpMarkers || this.state.currSnap?.markers;
    if (!markers || !markers.length) return;
    for (const m of markers) {
      if (m.kind !== MARKER_KIND.CHARGE) continue;
      const sp = this.scene.projectToScreen(m.point[0], m.point[1], m.point[2]);
      if (!sp || !Number.isFinite(sp.x) || !Number.isFinite(sp.y)) continue;
      const st = chargeRingStyle(m.target[0], m.target[1]);
      // Overcharge past the sane speed (no felt cap): violet, thicker, trembling, with no text.
      const lim = getThrowLimits(this.state.hello?.charged_throw || null);
      const reduceMotion = Boolean(globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
      const dz = throwDangerStyle(throwDanger(m.target[1], lim.sane, lim.safety), reduceMotion);
      if (dz.color) {
        st.color = dz.color;
        st.width *= dz.widthScale;
        const [jx, jy] = trembleOffset(m.slot, performance.now(), dz.tremblePx);
        sp.x += jx;
        sp.y += jy;
      }
      const r = 22;
      ctx.save();
      // The track of the ring.
      ctx.beginPath();
      ctx.arc(sp.x, sp.y, r, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(15, 23, 42, 0.28)";
      ctx.lineWidth = st.width + 3;
      ctx.stroke();
      // The filled part, from the top, clockwise.
      if (st.sweep > 0.001) {
        ctx.beginPath();
        ctx.arc(sp.x, sp.y, r, -Math.PI / 2, -Math.PI / 2 + st.sweep);
        ctx.strokeStyle = st.color;
        ctx.lineWidth = st.width;
        ctx.lineCap = "round";
        ctx.stroke();
      }
      if (st.label && AIM_SPEED_NUMBERS) {
        ctx.font = "700 13px system-ui, -apple-system, 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "bottom";
        ctx.lineWidth = 3.5;
        ctx.strokeStyle = "rgba(255, 255, 255, 0.92)";
        ctx.strokeText(st.label, sp.x, sp.y - r - 8);
        ctx.fillStyle = st.full ? "#b91c1c" : "#7c2d12";
        ctx.fillText(st.label, sp.x, sp.y - r - 8);
      }
      ctx.restore();
    }
  }

  _drawNailDragPreview(ctx) {
    if (this._wireTool !== 2 || (this.buttons & BTN.ACT) === 0 || !this._gesture) return;
    if (this._gesture.downMode !== "drag_nail") return;
    const sx = this._gesture.startX;
    const sy = this._gesture.startY;
    const cx = this.lastClientX;
    const cy = this.lastClientY;
    const d = Math.hypot(cx - sx, cy - sy);
    ctx.save();
    if (d > 8) {
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      ctx.lineTo(cx, cy);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.9)";
      ctx.lineWidth = 4;
      ctx.setLineDash([6, 5]);
      ctx.stroke();
      ctx.strokeStyle = "#e11d48";
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.beginPath();
    ctx.arc(cx, cy, 15, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.92)";
    ctx.lineWidth = 3.5;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cx, cy, 15, 0, Math.PI * 2);
    ctx.strokeStyle = "#e11d48";
    ctx.lineWidth = 2;
    ctx.stroke();
    const lbl = this._activePointerType === "touch" ? "Let go to nail" : "Release to nail";
    ctx.font = "700 12px system-ui, -apple-system, 'Segoe UI', sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "bottom";
    ctx.lineWidth = 3.2;
    ctx.strokeStyle = "rgba(255, 255, 255, 0.95)";
    ctx.strokeText(lbl, cx, cy - 22);
    ctx.fillStyle = "#9f1239";
    ctx.fillText(lbl, cx, cy - 22);
    ctx.restore();
  }

  _drawSlingshotOverlay(ctx, width) {
    const sl = this._slingshot;
    if (!sl || !sl.launch) return;
    const launch = sl.launch;
    const trace = sl.trace;
    const startSp = this.scene.projectToScreen(launch.startPos[0], launch.startPos[1], launch.startPos[2]);
    const pressSp = { x: sl.pressX, y: sl.pressY };
    const curSp = { x: sl.curX, y: sl.curY };
    const anchorSp = launch.mode === "side_slingshot" ? startSp : pressSp;

    ctx.save();
    // Color ramps cool blue -> amber -> red with charge (0..1). Past the sane
    // speed (no felt cap) it goes on to violet, the lines get thicker and the
    // aim itself trembles: the danger shows with no text, and the camera stays still.
    const hue = Math.round(215 - 210 * launch.charge);
    const reduceMotion = Boolean(globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
    const danger = launch.cancelled ? throwDangerStyle(0) : throwDangerStyle(launch.danger || 0, reduceMotion);
    const nowMs = performance.now();
    const jig = (i) => trembleOffset(i, nowMs, danger.tremblePx);
    const accent = launch.cancelled
      ? "#64748b"
      : launch.mode === "tap"
      ? "#2563eb"
      : danger.color || `hsl(${hue}, 90%, ${launch.charge >= 0.99 ? 46 : 50}%)`;

    // 1. Slingshot pull-back elastic band (from start anchor to finger/handle)
    const pullDist = Math.hypot(anchorSp.x - curSp.x, anchorSp.y - curSp.y);
    if (pullDist > 6) {
      ctx.beginPath();
      ctx.moveTo(anchorSp.x, anchorSp.y);
      ctx.lineTo(curSp.x, curSp.y);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.88)";
      ctx.lineWidth = 5;
      ctx.lineCap = "round";
      ctx.stroke();
      ctx.strokeStyle = launch.cancelled ? "#94a3b8" : "rgba(15, 23, 42, 0.55)";
      ctx.lineWidth = 2.4;
      ctx.stroke();

      // Pull handle dot
      ctx.beginPath();
      ctx.arc(curSp.x, curSp.y, 7, 0, Math.PI * 2);
      ctx.fillStyle = accent;
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    if (!launch.cancelled && trace && trace.points.length >= 2) {
      // 2. Crisp dotted ballistic flight path up to hit point on Boop or wall
      ctx.beginPath();
      for (let i = 0; i < trace.points.length; i++) {
        const p = trace.points[i];
        const sp = this.scene.projectToScreen(p[0], p[1], p[2]);
        const [jx, jy] = i === 0 ? [0, 0] : jig(i);
        if (i === 0) ctx.moveTo(sp.x, sp.y);
        else ctx.lineTo(sp.x + jx, sp.y + jy);
      }
      ctx.strokeStyle = "rgba(255, 255, 255, 0.92)";
      ctx.lineWidth = 4.6 * danger.widthScale;
      ctx.lineCap = "round";
      ctx.setLineDash([7, 7]);
      ctx.stroke();
      ctx.strokeStyle = accent;
      ctx.lineWidth = 2.6 * danger.widthScale;
      ctx.stroke();
      ctx.setLineDash([]);

      // 3. Bold directional launch arrow (length scales with launch speed)
      if (launch.mode === "side_slingshot") {
        const dx = sl.pressX - sl.curX;
        const dy = sl.pressY - sl.curY;
        const dn = Math.hypot(dx, dy);
        if (dn > 8) {
          const ux = dx / dn;
          const uy = dy / dn;
          const arrowLen = Math.min(130, Math.max(32, dn * 0.92));
          const [tjx, tjy] = jig(99);
          const tipX = startSp.x + ux * arrowLen + tjx;
          const tipY = startSp.y + uy * arrowLen + tjy;
          ctx.beginPath();
          ctx.moveTo(startSp.x, startSp.y);
          ctx.lineTo(tipX, tipY);
          ctx.strokeStyle = "rgba(255, 255, 255, 0.94)";
          ctx.lineWidth = 6.5 * danger.widthScale;
          ctx.lineCap = "round";
          ctx.stroke();
          ctx.strokeStyle = accent;
          ctx.lineWidth = 3.8 * danger.widthScale;
          ctx.stroke();

          // Arrowhead
          const headLen = 13 * Math.sqrt(danger.widthScale);
          const ang = Math.atan2(uy, ux);
          ctx.beginPath();
          ctx.moveTo(tipX, tipY);
          ctx.lineTo(tipX - headLen * Math.cos(ang - 0.5), tipY - headLen * Math.sin(ang - 0.5));
          ctx.lineTo(tipX - headLen * Math.cos(ang + 0.5), tipY - headLen * Math.sin(ang + 0.5));
          ctx.closePath();
          ctx.fillStyle = accent;
          ctx.fill();
          ctx.strokeStyle = "#ffffff";
          ctx.lineWidth = 1.6;
          ctx.stroke();
        }
      } else if (launch.mode === "front_slingshot" && launch.aimWorld) {
        // Front-into-screen power ring around aimed point on Boop
        const aimSp0 = this.scene.projectToScreen(launch.aimWorld[0], launch.aimWorld[1], launch.aimWorld[2]);
        const [rjx, rjy] = jig(77);
        const aimSp = { x: aimSp0.x + rjx, y: aimSp0.y + rjy };
        const r = 24;
        ctx.beginPath();
        ctx.arc(aimSp.x, aimSp.y, r, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(15, 23, 42, 0.30)";
        ctx.lineWidth = 7 * danger.widthScale;
        ctx.stroke();
        if (launch.charge > 0.005) {
          ctx.beginPath();
          ctx.arc(aimSp.x, aimSp.y, r, -Math.PI / 2, -Math.PI / 2 + launch.charge * Math.PI * 2);
          ctx.strokeStyle = accent;
          ctx.lineWidth = 5 * danger.widthScale;
          ctx.lineCap = "round";
          ctx.stroke();
        }
      }

      // 4. Target impact bullseye on Boop (or wall)
      // The ring sits where the flight first touches something: the line is the prop's path.
      const hitPt = trace.hitPoint;
      if (hitPt) {
        const hitSp = this.scene.projectToScreen(hitPt[0], hitPt[1], hitPt[2]);
        const onBoop = Boolean(trace.hitBoop);
        const ringR = onBoop ? 14 : 9;
        ctx.beginPath();
        ctx.arc(hitSp.x, hitSp.y, ringR, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(255, 255, 255, 0.95)";
        ctx.lineWidth = 4;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(hitSp.x, hitSp.y, ringR, 0, Math.PI * 2);
        ctx.strokeStyle = onBoop ? "#ea580c" : "#64748b";
        ctx.lineWidth = 2.2;
        ctx.stroke();
        if (onBoop) {
          ctx.beginPath();
          ctx.moveTo(hitSp.x - 6, hitSp.y);
          ctx.lineTo(hitSp.x + 6, hitSp.y);
          ctx.moveTo(hitSp.x, hitSp.y - 6);
          ctx.lineTo(hitSp.x, hitSp.y + 6);
          ctx.strokeStyle = "#ffffff";
          ctx.lineWidth = 3;
          ctx.stroke();
          ctx.strokeStyle = "#ea580c";
          ctx.lineWidth = 1.6;
          ctx.stroke();
        }
      }
    }

    // 5. Crisp cancel/aim pill positioned WELL ABOVE finger so touch never covers it.
    // The speed number shows only with AIM_SPEED_NUMBERS (off: no numbers over the play space).
    const speedInt = Math.round(launch.speed);
    const num = AIM_SPEED_NUMBERS ? `${speedInt} m/s` : "";
    const label = launch.cancelled
      ? "Let go to cancel"
      : launch.mode === "tap"
      ? num
        ? `${num} · Pull to aim`
        : "Pull to aim"
      : num;
    if (!label) {
      ctx.restore();
      return;
    }
    ctx.font = "700 13px system-ui, -apple-system, 'Segoe UI', sans-serif";
    const textW = ctx.measureText(label).width;
    const padX = 10;
    const pillW = textW + padX * 2;
    const pillH = 26;
    const rawX = launch.mode === "side_slingshot" ? startSp.x : pressSp.x;
    const pillX = Math.max(12, Math.min(width - pillW - 12, rawX - pillW * 0.5));
    const topAnchorY = Math.min(sl.pressY, sl.curY, startSp.y);
    const pillY = Math.max(60, topAnchorY - 56);

    ctx.beginPath();
    ctx.roundRect(pillX, pillY, pillW, pillH, 13);
    ctx.fillStyle = launch.cancelled ? "rgba(51, 65, 85, 0.92)" : "rgba(15, 23, 42, 0.88)";
    ctx.fill();
    ctx.strokeStyle = launch.cancelled ? "#94a3b8" : accent;
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = "#ffffff";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(label, pillX + pillW * 0.5, pillY + pillH * 0.5 + 0.5);
    ctx.restore();
  }

  _drawStrikeOverlay(ctx, width) {
    const st = this._strike;
    const nowMs = performance.now();
    if (st && st.trail.length >= 1) {
      ctx.save();
      const spd = st.speedWorld;
      const power = Math.max(0, Math.min(1, spd / 7.0));
      const hue = Math.round(38 - 34 * power);
      const color = `hsl(${hue}, 94%, 50%)`;

      // Motion ribbon trail
      if (st.trail.length >= 2) {
        ctx.beginPath();
        for (let i = 0; i < st.trail.length; i++) {
          const p = st.trail[i];
          if (i === 0) ctx.moveTo(p.x, p.y);
          else ctx.lineTo(p.x, p.y);
        }
        ctx.strokeStyle = "rgba(255, 255, 255, 0.88)";
        ctx.lineWidth = 8;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.stroke();
        ctx.strokeStyle = color;
        ctx.lineWidth = 4.5;
        ctx.stroke();
      }

      // Directional strike arrow ahead of the fist
      const v2 = Math.hypot(st.vel2d[0], st.vel2d[1]);
      if (v2 > 40) {
        const ux = st.vel2d[0] / v2;
        const uy = st.vel2d[1] / v2;
        const arrowLen = Math.min(84, Math.max(26, v2 * 0.065));
        const tx = st.curX + ux * arrowLen;
        const ty = st.curY + uy * arrowLen;
        ctx.beginPath();
        ctx.moveTo(st.curX, st.curY);
        ctx.lineTo(tx, ty);
        ctx.strokeStyle = "rgba(255, 255, 255, 0.94)";
        ctx.lineWidth = 6.5;
        ctx.lineCap = "round";
        ctx.stroke();
        ctx.strokeStyle = color;
        ctx.lineWidth = 3.8;
        ctx.stroke();
        const ang = Math.atan2(uy, ux);
        ctx.beginPath();
        ctx.moveTo(tx, ty);
        ctx.lineTo(tx - 12 * Math.cos(ang - 0.5), ty - 12 * Math.sin(ang - 0.5));
        ctx.lineTo(tx - 12 * Math.cos(ang + 0.5), ty - 12 * Math.sin(ang + 0.5));
        ctx.closePath();
        ctx.fillStyle = color;
        ctx.fill();
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }

      // Impact ring around fist
      ctx.beginPath();
      ctx.arc(st.curX, st.curY, 16 + power * 6, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.9)";
      ctx.lineWidth = 3.5;
      ctx.stroke();
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.stroke();

      // Speed readout pill well above finger (consistent m/s unit across Slap, Bat, and Slingshot)
      const spdInt = spd > 0.35 ? Math.max(1, Math.round(spd)) : 0;
      const label = spdInt > 0 ? (AIM_SPEED_NUMBERS ? `Slap · ${spdInt} m/s` : "") : "Swipe across Boop";
      if (!label) {
        ctx.restore();
        return;
      }
      ctx.font = "700 12px system-ui, -apple-system, 'Segoe UI', sans-serif";
      const pillW = ctx.measureText(label).width + 18;
      const pillH = 24;
      const pillX = Math.max(12, Math.min(width - pillW - 12, st.curX - pillW * 0.5));
      const pillY = Math.max(60, st.curY - 52);
      ctx.beginPath();
      ctx.roundRect(pillX, pillY, pillW, pillH, 12);
      ctx.fillStyle = "rgba(15, 23, 42, 0.86)";
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.8;
      ctx.stroke();
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(label, pillX + pillW * 0.5, pillY + pillH * 0.5 + 0.5);
      ctx.restore();
      return;
    }

    if (this._strikeFlash && !AIM_SPEED_NUMBERS) this._strikeFlash = null;
    if (this._strikeFlash) {
      const age = nowMs - this._strikeFlash.tMs;
      if (age > 340) {
        this._strikeFlash = null;
      } else {
        const alpha = 1 - age / 340;
        const sf = this._strikeFlash;
        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.font = "800 14px system-ui, -apple-system, 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "bottom";
        ctx.lineWidth = 3.5;
        ctx.strokeStyle = "rgba(255, 255, 255, 0.95)";
        const lbl = `${Math.max(1, Math.round(sf.speedMps || 3))} m/s`;
        ctx.strokeText(lbl, sf.x, sf.y - 24 - age * 0.04);
        ctx.fillStyle = "#ea580c";
        ctx.fillText(lbl, sf.x, sf.y - 24 - age * 0.04);
        ctx.restore();
      }
    }
  }

  _drawBatSwingOverlay(ctx, width) {
    if (this._wireTool !== 6 || (this.buttons & BTN.ACT) === 0) {
      if (this._batTrail.length) this._batTrail.length = 0;
      return;
    }
    const nowMs = performance.now();
    this._batTrail.push({ tMs: nowMs, x: this.lastClientX, y: this.lastClientY });
    while (this._batTrail.length > 10 || (this._batTrail.length > 2 && nowMs - this._batTrail[0].tMs > 120)) {
      this._batTrail.shift();
    }
    const trail = this._batTrail;
    if (trail.length < 2) return;
    const oldest = trail[0];
    const newest = trail[trail.length - 1];
    const dt = Math.max(0.016, (newest.tMs - oldest.tMs) * 0.001);
    const vx = (newest.x - oldest.x) / dt;
    const vy = (newest.y - oldest.y) / dt;
    const spdPx = Math.hypot(vx, vy);
    const estMps = Math.min(14, spdPx * 0.011);
    const power = Math.max(0, Math.min(1, estMps / 10));
    const hue = Math.round(40 - 36 * power);
    const color = `hsl(${hue}, 92%, 48%)`;

    ctx.save();
    // Bat swing arc trail
    ctx.beginPath();
    for (let i = 0; i < trail.length; i++) {
      if (i === 0) ctx.moveTo(trail[i].x, trail[i].y);
      else ctx.lineTo(trail[i].x, trail[i].y);
    }
    ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
    ctx.lineWidth = 9;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.stroke();
    ctx.strokeStyle = color;
    ctx.lineWidth = 4.5;
    ctx.stroke();

    if (spdPx > 60) {
      const ux = vx / spdPx;
      const uy = vy / spdPx;
      const len = Math.min(72, Math.max(24, spdPx * 0.055));
      const tx = newest.x + ux * len;
      const ty = newest.y + uy * len;
      ctx.beginPath();
      ctx.moveTo(newest.x, newest.y);
      ctx.lineTo(tx, ty);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.92)";
      ctx.lineWidth = 6;
      ctx.stroke();
      ctx.strokeStyle = color;
      ctx.lineWidth = 3.5;
      ctx.stroke();
      const ang = Math.atan2(uy, ux);
      ctx.beginPath();
      ctx.moveTo(tx, ty);
      ctx.lineTo(tx - 12 * Math.cos(ang - 0.5), ty - 12 * Math.sin(ang - 0.5));
      ctx.lineTo(tx - 12 * Math.cos(ang + 0.5), ty - 12 * Math.sin(ang + 0.5));
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    const label = estMps >= 0.8 ? (AIM_SPEED_NUMBERS ? `Bat · ${Math.round(estMps)} m/s` : "") : "Swing across Boop";
    if (!label) {
      ctx.restore();
      return;
    }
    ctx.font = "700 12px system-ui, -apple-system, 'Segoe UI', sans-serif";
    const pillW = ctx.measureText(label).width + 18;
    const pillH = 24;
    const pillX = Math.max(12, Math.min(width - pillW - 12, newest.x - pillW * 0.5));
    const pillY = Math.max(60, newest.y - 54);
    ctx.beginPath();
    ctx.roundRect(pillX, pillY, pillW, pillH, 12);
    ctx.fillStyle = "rgba(15, 23, 42, 0.86)";
    ctx.fill();
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.8;
    ctx.stroke();
    ctx.fillStyle = "#ffffff";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(label, pillX + pillW * 0.5, pillY + pillH * 0.5 + 0.5);
    ctx.restore();
  }

  _drawToolPreviewOverlay(ctx, width) {
    const tool = this.activeTool;
    const isActing = (this.buttons & BTN.ACT) !== 0;
    const nowMs = performance.now();

    // Expanding fiery shockwave burst flash after Blast tap/click
    if (this._blastFlash) {
      const age = nowMs - this._blastFlash.tMs;
      if (age > 320) {
        this._blastFlash = null;
      } else {
        const p = age / 320;
        const bf = this._blastFlash;
        ctx.save();
        ctx.globalAlpha = 1 - p;
        for (const mul of [0.55, 1.0]) {
          ctx.beginPath();
          ctx.arc(bf.x, bf.y, (18 + p * 82) * mul, 0, Math.PI * 2);
          ctx.strokeStyle = mul < 0.8 ? "#fef08a" : "#f97316";
          ctx.lineWidth = 4 * (1 - p) + 1.5;
          ctx.stroke();
        }
        ctx.restore();
      }
    }

    const previewTools = tool === 10 || tool === 11 || tool === 12 || tool === 13 || tool === 14 || tool === 16;
    if (!previewTools || this.camDragMode) return;
    const showHover = !isActing && this.pointerInside && this._activePointerType !== "touch";
    if (!isActing && !showHover) return;

    const sx = isActing && this._gesture ? this._gesture.startX : this.lastClientX;
    const sy = isActing && this._gesture ? this._gesture.startY : this.lastClientY;
    const cx = this.lastClientX;
    const cy = this.lastClientY;

    ctx.save();
    ctx.globalAlpha = isActing ? 0.98 : 0.72;

    const drawBadge = (text, accent, ax, ay) => {
      ctx.font = "700 12px system-ui, -apple-system, 'Segoe UI', sans-serif";
      const pw = ctx.measureText(text).width + 18;
      const ph = 24;
      const px = Math.max(12, Math.min(width - pw - 12, ax - pw * 0.5));
      const py = Math.max(60, ay - 52);
      ctx.beginPath();
      ctx.roundRect(px, py, pw, ph, 12);
      ctx.fillStyle = "rgba(15, 23, 42, 0.86)";
      ctx.fill();
      ctx.strokeStyle = accent;
      ctx.lineWidth = 1.8;
      ctx.stroke();
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(text, px + pw * 0.5, py + ph * 0.5 + 0.5);
    };

    if (tool === 10) {
      // Fan: blue wind-cone housing + 3 directional wind arrows along drag (or toward Boop)
      let dx = cx - sx;
      let dy = cy - sy;
      let d = Math.hypot(dx, dy);
      if (d < 12) {
        const bc = this._getPrimaryBoopCenter();
        const bsp = this.scene.projectToScreen(bc[0], bc[1], bc[2]);
        dx = bsp.x - sx;
        dy = bsp.y - sy;
        d = Math.hypot(dx, dy) || 1;
      }
      const ux = dx / d;
      const uy = dy / d;
      const px = -uy;
      const py = ux;
      const len = Math.min(96, Math.max(44, d));
      ctx.beginPath();
      ctx.arc(sx, sy, 14, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(14, 165, 233, 0.24)";
      ctx.fill();
      ctx.strokeStyle = "#0284c7";
      ctx.lineWidth = 2.4;
      ctx.stroke();
      for (const off of [-10, 0, 10]) {
        const bx = sx + px * off + ux * 16;
        const by = sy + py * off + uy * 16;
        const ex = bx + ux * (len - 12);
        const ey = by + uy * (len - 12);
        ctx.beginPath();
        ctx.moveTo(bx, by);
        ctx.lineTo(ex, ey);
        ctx.strokeStyle = "rgba(255, 255, 255, 0.9)";
        ctx.lineWidth = 4.2;
        ctx.lineCap = "round";
        ctx.stroke();
        ctx.strokeStyle = "#0ea5e9";
        ctx.lineWidth = 2.2;
        ctx.stroke();
        const ang = Math.atan2(uy, ux);
        ctx.beginPath();
        ctx.moveTo(ex, ey);
        ctx.lineTo(ex - 8 * Math.cos(ang - 0.55), ey - 8 * Math.sin(ang - 0.55));
        ctx.lineTo(ex - 8 * Math.cos(ang + 0.55), ey - 8 * Math.sin(ang + 0.55));
        ctx.closePath();
        ctx.fillStyle = "#0284c7";
        ctx.fill();
      }
      drawBadge(isActing ? "Fan · Drag to aim" : "Fan · Blows wind", "#0ea5e9", sx, sy);
    } else if (tool === 11) {
      // Swirl: violet double spiral funnel + curved spin arrows
      const phase = nowMs * 0.004;
      ctx.strokeStyle = "#8b5cf6";
      ctx.lineWidth = 2.6;
      for (let arm = 0; arm < 2; arm++) {
        ctx.beginPath();
        for (let i = 0; i <= 26; i++) {
          const t = i / 26;
          const a = phase + arm * Math.PI + t * Math.PI * 2.4;
          const r = 6 + t * 26;
          const x = cx + Math.cos(a) * r;
          const y = cy + Math.sin(a) * r;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
      }
      drawBadge("Swirl · Spins Boop", "#8b5cf6", cx, cy);
    } else if (tool === 12) {
      // Freeze: crisp icy cyan 6-point hexagonal snowflake crystal (totally distinct from Soften!)
      const r = isActing ? 26 : 20;
      ctx.beginPath();
      for (let k = 0; k < 6; k++) {
        const a = (k * Math.PI) / 3 - Math.PI / 6;
        const hx = cx + Math.cos(a) * r;
        const hy = cy + Math.sin(a) * r;
        if (k === 0) ctx.moveTo(hx, hy);
        else ctx.lineTo(hx, hy);
      }
      ctx.closePath();
      ctx.fillStyle = "rgba(34, 211, 238, 0.22)";
      ctx.fill();
      ctx.strokeStyle = "#06b6d4";
      ctx.lineWidth = 2.4;
      ctx.stroke();
      for (let k = 0; k < 3; k++) {
        const a = (k * Math.PI) / 3;
        ctx.beginPath();
        ctx.moveTo(cx - Math.cos(a) * (r + 5), cy - Math.sin(a) * (r + 5));
        ctx.lineTo(cx + Math.cos(a) * (r + 5), cy + Math.sin(a) * (r + 5));
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 3.2;
        ctx.stroke();
        ctx.strokeStyle = "#0891b2";
        ctx.lineWidth = 1.8;
        ctx.stroke();
      }
      drawBadge("Freeze · Solid ice", "#06b6d4", cx, cy);
    } else if (tool === 13) {
      // Soften: warm pink-coral wavy melty jelly rings + melt drops (totally distinct from Freeze!)
      const r = isActing ? 24 : 18;
      ctx.beginPath();
      for (let i = 0; i <= 32; i++) {
        const a = (i / 32) * Math.PI * 2;
        const wob = 1 + 0.16 * Math.sin(a * 5 + nowMs * 0.006);
        const x = cx + Math.cos(a) * r * wob;
        const y = cy + Math.sin(a) * r * wob;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.fillStyle = "rgba(244, 114, 182, 0.26)";
      ctx.fill();
      ctx.strokeStyle = "#ec4899";
      ctx.lineWidth = 2.6;
      ctx.stroke();
      for (const [ox, oy, dr] of [[-12, 16, 4.5], [14, 14, 3.8], [0, 22, 5.2]]) {
        ctx.beginPath();
        ctx.arc(cx + ox, cy + oy, dr, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(236, 72, 153, 0.72)";
        ctx.fill();
      }
      drawBadge("Soften · Melty jelly", "#ec4899", cx, cy);
    } else if (tool === 14) {
      // Glue Wall: lime-green sticky splat preview
      ctx.beginPath();
      for (let i = 0; i <= 24; i++) {
        const a = (i / 24) * Math.PI * 2;
        const rad = 16 + 5 * Math.sin(a * 6);
        const x = cx + Math.cos(a) * rad;
        const y = cy + Math.sin(a) * rad;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.fillStyle = "rgba(132, 204, 22, 0.34)";
      ctx.fill();
      ctx.strokeStyle = "#65a30d";
      ctx.lineWidth = 2.4;
      ctx.stroke();
      drawBadge(
        this._activePointerType === "touch" ? "Glue Wall · Tap surface" : "Glue Wall · Click surface",
        "#65a30d",
        cx,
        cy
      );
    } else if (tool === 16) {
      // Blast: concentric fiery orange shockwave rings
      for (const [r, dash] of [[14, []], [26, [6, 4]], [38, [4, 5]]]) {
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.setLineDash(dash);
        ctx.strokeStyle = "#f97316";
        ctx.lineWidth = r < 20 ? 2.8 : 2.0;
        ctx.stroke();
      }
      ctx.setLineDash([]);
      drawBadge("Blast · Shockwave", "#f97316", cx, cy);
    }
    ctx.restore();
  }

  /**
   * Draw active nail marker halos and predicted ballistic arc/reticle for prop tools
   * (Ball / Crate / Bowling) onto the 2D overlay canvas.
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} width
   * @param {number} height
   */
  drawPropAimOverlay(ctx, width, height) {
    ctx.clearRect(0, 0, width, height);
    this._drawNailOverlayMarkers(ctx);
    this._drawNailDragPreview(ctx);
    this._drawChargeRing(ctx);
    this._drawStrikeOverlay(ctx, width);
    this._drawBatSwingOverlay(ctx, width);
    this._drawToolPreviewOverlay(ctx, width);
    if (this._slingshot) {
      this._drawSlingshotOverlay(ctx, width);
      return;
    }
    if (!PROP_THROW_TOOLS.has(this.activeTool) || this.camDragMode) return;
    const isActing = (this.buttons & BTN.ACT) !== 0;
    // Show subtle hover reticle on mouse before click; full bright arc while pressing/holding
    const showHover = !isActing && this.pointerInside && this._activePointerType !== "touch";
    if (!isActing && !showHover) return;
    const snap = this.state.currSnap;
    if (!snap) return;

    const roomMin = this.scene.roomMin || [-1.2, 0.0, -0.8];
    const roomMax = this.scene.roomMax || [1.2, 1.5, 0.8];
    const grav = snap.gravity || [0, -9.81, 0];
    const propR = this._propSpecNow(this.activeTool).radius;
    const launchSpeed = PROP_THROW_SPEEDS[this.activeTool] ?? 5.8;
    const { safety: throwSafety } = getThrowLimits(this.state.hello?.charged_throw || null);

    const heldProp = isActing
      ? (this.state.interpProps || []).find((p) => (p.flags & PROP_FLAG.HELD) !== 0)
      : null;
    const ray = this.scene.getRayFromClientPoint(this.lastClientX, this.lastClientY);

    // Estimate live drag fling velocity from recent held-prop positions
    let flingVel = null;
    if (isActing && this._heldPropTrail.length >= 2 && this._heldPropMaxDrag >= 0.06) {
      const latest = this._heldPropTrail[this._heldPropTrail.length - 1];
      let oldest = this._heldPropTrail[0];
      for (let i = this._heldPropTrail.length - 2; i >= 0; i--) {
        if (latest.tMs - this._heldPropTrail[i].tMs <= 80 || i === this._heldPropTrail.length - 2) {
          oldest = this._heldPropTrail[i];
        } else {
          break;
        }
      }
      const dtSec = Math.max(0.016, (latest.tMs - oldest.tMs) * 0.001);
      let vx = (latest.pos[0] - oldest.pos[0]) / dtSec;
      let vy = (latest.pos[1] - oldest.pos[1]) / dtSec;
      let vz = (latest.pos[2] - oldest.pos[2]) / dtSec;
      const sp = Math.hypot(vx, vy, vz);
      // The server boosts a fast fling past the sane hand speed (no felt cap).
      const boosted = boostPastSane(sp, undefined, undefined, throwSafety);
      if (sp > 1e-6 && boosted !== sp) {
        const s = boosted / sp;
        vx *= s;
        vy *= s;
        vz *= s;
      }
      if (sp >= 0.5) {
        flingVel = [vx, vy, vz];
      }
    }

    let startPos;
    let vel;
    let targetWorld = null;
    let lockedOnBoop = false;
    let maxTime = 0.42;

    if (flingVel && heldProp) {
      startPos = [heldProp.pos[0], heldProp.pos[1], heldProp.pos[2]];
      vel = flingVel;
    } else {
      // Tap/click throw mode: predict arc straight at the aimed point on Boop or plane
      const pick = this._computeForgivingTouchPick(this.lastClientX, this.lastClientY);
      const surfPos = this.scene.surfaceBuffers?.weldedPos || this.state.interpPos;
      if (pick && surfPos && pick.vertex * 3 + 2 < surfPos.length && (this._activePointerType === "touch" || pick.distPx <= 22)) {
        const o = pick.vertex * 3;
        targetWorld = [surfPos[o], surfPos[o + 1], surfPos[o + 2]];
        lockedOnBoop = true;
      } else {
        const planePt = this._viewTarget();
        targetWorld = this.scene.intersectViewPlane(ray, planePt, this.depthOffset) || [0, 0.25, 0];
      }
      startPos = heldProp
        ? [heldProp.pos[0], heldProp.pos[1], heldProp.pos[2]]
        : computeCameraSideSpawnPoint(ray.origin, ray.dir, targetWorld, propR, roomMin, roomMax);
      vel = computeTapThrowVelocity(startPos, targetWorld, grav, launchSpeed, throwSafety);
      const dist = Math.hypot(
        targetWorld[0] - startPos[0],
        targetWorld[1] - startPos[1],
        targetWorld[2] - startPos[2]
      );
      maxTime = Math.max(0.06, Math.min(0.42, dist / Math.max(1.5, launchSpeed)));
    }

    const arc = computeBallisticArc(startPos, vel, grav, roomMin, roomMax, {
      steps: 16,
      maxTime,
      propRadius: propR,
    });
    if (arc.points.length < 2) return;

    const accent = flingVel ? "#2563eb" : lockedOnBoop ? "#ea580c" : "#475569";
    ctx.save();
    ctx.globalAlpha = isActing ? 1.0 : 0.62;

    // Draw crisp dashed trajectory path
    ctx.beginPath();
    for (let i = 0; i < arc.points.length; i++) {
      const p = arc.points[i];
      const sp = this.scene.projectToScreen(p[0], p[1], p[2]);
      if (i === 0) ctx.moveTo(sp.x, sp.y);
      else ctx.lineTo(sp.x, sp.y);
    }
    ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
    ctx.lineWidth = isActing ? 4 : 3;
    ctx.lineCap = "round";
    ctx.setLineDash([7, 7]);
    ctx.stroke();

    ctx.strokeStyle = accent;
    ctx.lineWidth = isActing ? 2.2 : 1.7;
    ctx.stroke();
    ctx.setLineDash([]);

    // Draw target crosshair ring at the aimed point (snaps on Boop when locked on)
    const endPt = targetWorld || arc.points[arc.points.length - 1];
    const endSp = this.scene.projectToScreen(endPt[0], endPt[1], endPt[2]);
    const ringR = lockedOnBoop ? 13 : 10;
    ctx.beginPath();
    ctx.arc(endSp.x, endSp.y, ringR, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.92)";
    ctx.lineWidth = 3.5;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(endSp.x, endSp.y, ringR, 0, Math.PI * 2);
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(endSp.x, endSp.y, 3, 0, Math.PI * 2);
    ctx.fillStyle = accent;
    ctx.fill();
    ctx.restore();
  }

  _readModifiers(ev) {
    let m = 0;
    if (ev.shiftKey) m |= MOD.SHIFT;
    if (ev.ctrlKey) m |= MOD.CTRL;
    if (ev.altKey) m |= MOD.ALT;
    return m;
  }

  _bindEvents() {
    const c = this.canvas;

    c.addEventListener("contextmenu", (ev) => ev.preventDefault());
    c.addEventListener("selectstart", (ev) => ev.preventDefault());

    // Early touchstart audio unlock for iOS Safari / WebKit + prevent native long-press callout & page pinch-zoom
    // (Pointer Events still fire normally; holding still on a prop tool stays clean for server-measured charged throws.)
    c.addEventListener(
      "touchstart",
      (ev) => {
        this.hasUserGesture = true;
        if (this.onUserGesture) this.onUserGesture();
        if (ev.cancelable) ev.preventDefault();
      },
      { passive: false }
    );
    c.addEventListener(
      "touchmove",
      (ev) => {
        if (ev.touches && ev.touches.length >= 2 && ev.cancelable) ev.preventDefault();
      },
      { passive: false }
    );
    c.addEventListener("gesturestart", (ev) => ev.preventDefault());
    c.addEventListener("gesturechange", (ev) => ev.preventDefault());

    c.addEventListener("pointerdown", (ev) => {
      this.hasUserGesture = true;
      if (this.onUserGesture) this.onUserGesture();
      this.pointerInside = true;
      this.modifiers = this._readModifiers(ev);

      // ---- Touch input (native multi-touch + fat-finger forgiving pick) ----
      if (ev.pointerType === "touch") {
        ev.preventDefault();
        const nowMs = performance.now();
        this._activeTouches.set(ev.pointerId, {
          x: ev.clientX,
          y: ev.clientY,
          startX: ev.clientX,
          startY: ev.clientY,
          downMs: nowMs,
          maxMovePx: 0,
          consumedByCamera: false,
        });

        if (this._activeTouches.size === 1) {
          this.depthOffset = 0;
          this.activePointerId = ev.pointerId;
          this._activePointerType = "touch";
          this.lastClientX = ev.clientX;
          this.lastClientY = ev.clientY;
          this._virtualClientX = ev.clientX;
          this._virtualClientY = ev.clientY;
          this._lastMoveMs = nowMs;
          this._grabStartPoint = null;
          this._grabStartTarget = null;
          this._grabStiffnessRatio = 1.0;
          this._touchTrail = [{ tMs: nowMs, x: ev.clientX, y: ev.clientY }];

          const nearNail =
            this.activeTool === 0 || this.activeTool === 2
              ? this._findNearNail(ev.clientX, ev.clientY, true)
              : null;
          const pick = this._computeForgivingTouchPick(ev.clientX, ev.clientY);
          const hasActiveNail = this._hasActiveNail();
          const downMode = decidePointerDownMode({
            activeTool: this.activeTool,
            pickedBody: Boolean(pick),
            nearNail: Boolean(nearNail),
            hasActiveNail,
          });

          try {
            c.setPointerCapture(ev.pointerId);
          } catch {
            // ignore
          }

          if (PROP_THROW_TOOLS.has(this.activeTool)) {
            this._touchPickedBody = false;
            this._gesture = null;
            this._beginSlingshot(ev.clientX, ev.clientY, true);
            this._updateLocalCursor();
            return;
          }

          if (this.activeTool === 1) {
            this._touchPickedBody = false;
            this._gesture = null;
            this._beginStrike(ev.clientX, ev.clientY, true, pick);
            this._updateLocalCursor();
            return;
          }

          // Instant Nail remove (no stuck grab possible); drag_nail sends tool=2 live so drag lifts & pins on release!
          if (downMode === "remove_nail" && nearNail) {
            this._touchPickedBody = false;
            this._gesture = null;
            this._wireTool = this.activeTool;
            this.buttons = 0;
            this._sendToolPulseAt(2, nearNail.screenX, nearNail.screenY, 0xffffffff, this.state.topoEpoch);
            this._updateLocalCursor();
            return;
          }

          if (pick) {
            this._pendingPickVertex = pick.vertex;
            this._pendingPickEpoch = this.state.topoEpoch;
            this._touchPickedBody = true;
          } else {
            this._pendingPickVertex = 0xffffffff;
            this._pendingPickEpoch = this.state.topoEpoch;
            this._touchPickedBody = false;
          }

          // Hand grabs use wire tool 0; Nail drag_nail uses wire tool 2 directly so server drags & pins on release!
          const useGrabWire =
            downMode === "grab_or_tap_poke" ||
            downMode === "pending_nail_remove";
          this._wireTool = useGrabWire ? 0 : this.activeTool;

          this._gesture = {
            downMode,
            downMs: nowMs,
            startX: ev.clientX,
            startY: ev.clientY,
            maxMovePx: 0,
            tapPickVertex: pick ? pick.vertex : 0xffffffff,
            tapPickEpoch: this.state.topoEpoch,
            nailTarget: nearNail ? nearNail.marker.target.slice() : null,
            dragReported: false,
            lastSlapMs: 0,
            isTouch: true,
          };

          this.buttons |= BTN.ACT;
          if (this._wireTool === 16) {
            this._blastFlash = { x: ev.clientX, y: ev.clientY, tMs: nowMs };
          }
          if (this._wireTool === 0 && pick) {
            this._pendingGrabProbe = {
              pressMs: nowMs,
              pressFrame: this.state.drawnFrame,
              pressRaf: this._rafCounter,
            };
          }
          this._sendNow();
          this._pendingPickVertex = 0xffffffff;
          this._updateLocalCursor();
          return;
        }

        if (this._activeTouches.size === 2) {
          // Determine whether Finger 1 is an already-held active grab (protect it!)
          // or a simultaneous two-finger pinch/pan (even if Finger 1 touched Boop < 100 ms ago).
          let firstTouch = null;
          for (const [id, info] of this._activeTouches.entries()) {
            if (id !== ev.pointerId) {
              firstTouch = info;
              break;
            }
          }
          const decision = decideSecondFingerAction({
            isHolding: this._isHoldingBodyOrProp(),
            serverConfirmedHold: this._isServerConfirmedHold(),
            firstFingerAgeMs: firstTouch ? nowMs - firstTouch.downMs : Infinity,
            firstFingerMovePx: firstTouch ? firstTouch.maxMovePx : Infinity,
          });
          if (decision === "keep_grab") {
            return;
          }
          // Cancel any tentative touch grab cleanly (zero throw, zero grab stuck!)
          if (this._slingshot) {
            this._cancelSlingshot();
          }
          if (this._strike) {
            this._endStrike(true);
          }
          if (this.buttons & BTN.ACT) {
            this.buttons = BTN.CANCEL;
            this._sendNow();
            this.buttons = 0;
            this._wireTool = this.activeTool;
            this.activePointerId = null;
            this._touchPickedBody = false;
            this._pendingPickVertex = 0xffffffff;
            this._gesture = null;
            this.pseudoHaptics.onGrabEnd();
            this._sendNow();
          }
          for (const info of this._activeTouches.values()) {
            info.consumedByCamera = true;
          }
          const pts = Array.from(this._activeTouches.values());
          this._pinchGesture = createTwoFingerSession(pts[0].x, pts[0].y, pts[1].x, pts[1].y, nowMs);
          this.camDragMode = "pinch";
          this._updateLocalCursor();
        }
        return;
      }

      // ---- Mouse / pen input ----
      this.lastClientX = ev.clientX;
      this.lastClientY = ev.clientY;
      this._activePointerType = ev.pointerType || "mouse";

      // Camera controls: middle button OR Alt + left button (never sent to server)
      if (ev.button === 1 || (ev.button === 0 && ev.altKey)) {
        this.camDragMode = ev.button === 1 && ev.shiftKey ? "pan" : "orbit";
        this.camLastX = ev.clientX;
        this.camLastY = ev.clientY;
        try {
          c.setPointerCapture(ev.pointerId);
        } catch {
          // ignore
        }
        ev.preventDefault();
        return;
      }

      if (ev.button === 0) {
        const nowMs = performance.now();
        this.depthOffset = 0;
        this.activePointerId = ev.pointerId;
        this._touchPickedBody = false;
        this._pendingPickVertex = 0xffffffff;
        this._virtualClientX = ev.clientX;
        this._virtualClientY = ev.clientY;
        this._lastMoveMs = nowMs;
        this._grabStartPoint = null;
        this._grabStartTarget = null;
        this._grabStiffnessRatio = 1.0;

        const nearNail =
          this.activeTool === 0 || this.activeTool === 2
            ? this._findNearNail(ev.clientX, ev.clientY, false)
            : null;
        const mousePick =
          this.activeTool === 0 || this.activeTool === 2 ? this._pressPick(ev.clientX, ev.clientY, 20) : null;
        const directMousePick = mousePick && mousePick.distPx <= 20 ? mousePick : null;
        const hasActiveNail = this._hasActiveNail();
        const downMode = decidePointerDownMode({
          activeTool: this.activeTool,
          pickedBody: Boolean(directMousePick),
          nearNail: Boolean(nearNail),
          hasActiveNail,
        });

        try {
          c.setPointerCapture(ev.pointerId);
        } catch {
          // ignore
        }

        if (PROP_THROW_TOOLS.has(this.activeTool)) {
          this._gesture = null;
          this._beginSlingshot(ev.clientX, ev.clientY, false);
          this._updateLocalCursor();
          return;
        }

        if (this.activeTool === 1) {
          this._gesture = null;
          const strikePick = this._pressPick(ev.clientX, ev.clientY, 22);
          const directStrikePick = strikePick && strikePick.distPx <= 22 ? strikePick : null;
          this._beginStrike(ev.clientX, ev.clientY, false, directStrikePick);
          this._updateLocalCursor();
          return;
        }

        if (downMode === "remove_nail" && nearNail) {
          this._gesture = null;
          this._wireTool = this.activeTool;
          this.buttons = 0;
          this._sendToolPulseAt(2, nearNail.screenX, nearNail.screenY, 0xffffffff, this.state.topoEpoch);
          this._updateLocalCursor();
          return;
        }

        const useGrabWire =
          downMode === "grab_or_tap_poke" ||
          downMode === "pending_nail_remove";
        this._wireTool = useGrabWire ? 0 : this.activeTool;
        if (downMode === "drag_nail" && directMousePick) {
          this._pendingPickVertex = directMousePick.vertex;
          this._pendingPickEpoch = this.state.topoEpoch;
        }
        // A press where a moving Boop was a moment before: the server's own pick of the press
        // ray would miss him, so the press names the picked place of Boop.
        const lagGrab = downMode === "grab_or_tap_poke" && directMousePick && directMousePick.lagMs > 0;
        if (lagGrab) {
          this._pendingPickVertex = directMousePick.vertex;
          this._pendingPickEpoch = this.state.topoEpoch;
        }
        this._touchPickedBody = Boolean(directMousePick);
        this._gesture = {
          downMode,
          downMs: nowMs,
          startX: ev.clientX,
          startY: ev.clientY,
          maxMovePx: 0,
          tapPickVertex: directMousePick ? directMousePick.vertex : 0xffffffff,
          tapPickEpoch: this.state.topoEpoch,
          nailTarget: nearNail ? nearNail.marker.target.slice() : null,
          dragReported: false,
          lastSlapMs: 0,
          isTouch: false,
        };

        this.buttons |= BTN.ACT;
        if (this._wireTool === 16) {
          this._blastFlash = { x: ev.clientX, y: ev.clientY, tMs: nowMs };
        }
        if (this._wireTool === 0) {
          this._pendingGrabProbe = {
            pressMs: this._lastMoveMs,
            pressFrame: this.state.drawnFrame,
            pressRaf: this._rafCounter,
          };
        }
        this._sendNow();
        if (lagGrab) this._pendingPickVertex = 0xffffffff;
        this._updateLocalCursor();
      } else if (ev.button === 2) {
        if (this._slingshot) {
          this._cancelSlingshot();
          this.activePointerId = null;
          this._updateLocalCursor();
          return;
        }
        this.buttons |= BTN.CANCEL;
        this.buttons &= ~BTN.ACT;
        this.depthOffset = 0;
        this._gesture = null;
        this._wireTool = this.activeTool;
        this.pseudoHaptics.onEscape();
        this._virtualClientX = ev.clientX;
        this._virtualClientY = ev.clientY;
        this._sendNow();
        this._updateLocalCursor();
      }
    });

    c.addEventListener("pointermove", (ev) => {
      this.pointerInside = true;
      this.modifiers = this._readModifiers(ev);

      // Process every coalesced hardware sample (120/240 Hz mice & touchscreens) so
      // high-speed flicks never lose velocity between animation frames.
      const coalesced = typeof ev.getCoalescedEvents === "function" ? ev.getCoalescedEvents() : null;
      const samples = coalesced && coalesced.length > 0 ? coalesced : [ev];

      // ---- Touch move ----
      if (ev.pointerType === "touch") {
        const tracked = this._activeTouches.get(ev.pointerId);
        if (!tracked) return;
        const newest = samples[samples.length - 1];
        tracked.x = newest.clientX;
        tracked.y = newest.clientY;
        const moveDist = Math.hypot(newest.clientX - tracked.startX, newest.clientY - tracked.startY);
        if (moveDist > tracked.maxMovePx) tracked.maxMovePx = moveDist;

        if (this._pinchGesture) {
          if (this._activeTouches.size >= 2) {
            const pts = Array.from(this._activeTouches.values());
            const step = stepTwoFingerSession(
              this._pinchGesture,
              pts[0].x,
              pts[0].y,
              pts[1].x,
              pts[1].y,
              { touchOrbit: this.touchOrbitEnabled, nowMs: performance.now() }
            );
            if (step.action === "zoom") {
              this.scene.zoomBy(-step.dDist * 3.2);
            } else if (step.action === "pan") {
              this.scene.panBy(step.dx, step.dy);
            } else if (step.action === "orbit") {
              this.scene.orbitBy(step.dx, step.dy);
            }
          }
          return;
        }

        // Ignore movement of any secondary finger while primary finger owns the grab
        if (this.activePointerId !== null && ev.pointerId !== this.activePointerId) {
          return;
        }
        if (tracked.consumedByCamera) {
          return;
        }
      }

      if (this._slingshot) {
        const newest = samples[samples.length - 1];
        this.lastClientX = newest.clientX;
        this.lastClientY = newest.clientY;
        this._virtualClientX = newest.clientX;
        this._virtualClientY = newest.clientY;
        this._updateSlingshot(newest.clientX, newest.clientY);
        this._updateLocalCursor();
        return;
      }

      if (this._strike) {
        const newest = samples[samples.length - 1];
        const tMs = Number.isFinite(newest.timeStamp) && newest.timeStamp > 0 ? newest.timeStamp : performance.now();
        this.lastClientX = newest.clientX;
        this.lastClientY = newest.clientY;
        this._virtualClientX = newest.clientX;
        this._virtualClientY = newest.clientY;
        this._updateStrike(newest.clientX, newest.clientY, tMs);
        this._updateLocalCursor();
        return;
      }

      if (this.camDragMode) {
        const newest = samples[samples.length - 1];
        this.lastClientX = newest.clientX;
        this.lastClientY = newest.clientY;
        const dx = newest.clientX - this.camLastX;
        const dy = newest.clientY - this.camLastY;
        this.camLastX = newest.clientX;
        this.camLastY = newest.clientY;
        if (this.camDragMode === "pan") {
          this.scene.panBy(dx, dy);
        } else {
          this.scene.orbitBy(dx, dy);
        }
        this._virtualClientX = newest.clientX;
        this._virtualClientY = newest.clientY;
        this._updateLocalCursor();
        return;
      }

      const eventNowMs =
        Number.isFinite(ev.timeStamp) && ev.timeStamp > 0 ? ev.timeStamp : performance.now();
      const totalSpanMs = Math.max(0.5, eventNowMs - this._lastMoveMs);
      const perSampleMs = totalSpanMs / samples.length;

      for (let sIdx = 0; sIdx < samples.length; sIdx++) {
        const sample = samples[sIdx];
        const sx = sample.clientX;
        const sy = sample.clientY;
        const rawDx = sx - this.lastClientX;
        const rawDy = sy - this.lastClientY;
        this.lastClientX = sx;
        this.lastClientY = sy;

        const sampleMs =
          Number.isFinite(sample.timeStamp) && sample.timeStamp > 0
            ? sample.timeStamp
            : this._lastMoveMs + perSampleMs;
        const dt = Math.min(0.1, Math.max(5e-4, (sampleMs - this._lastMoveMs) * 0.001));
        this._lastMoveMs = Math.max(this._lastMoveMs, sampleMs);

        if (ev.pointerType === "touch") {
          this._recordTouchTrail(sampleMs, sx, sy);
        }

        // Track gesture displacement, first-play drag step, and fast swipe-slap on Hand
        if (this._gesture && (this.buttons & BTN.ACT)) {
          const gd = Math.hypot(sx - this._gesture.startX, sy - this._gesture.startY);
          if (gd > this._gesture.maxMovePx) this._gesture.maxMovePx = gd;
          if (
            !this._gesture.dragReported &&
            this._wireTool === 0 &&
            this._touchPickedBody &&
            this._gesture.maxMovePx >= 28
          ) {
            this._gesture.dragReported = true;
            if (this.onGuideAction) this.onGuideAction("drag");
          }
          if (
            this._gesture.downMode === "empty_or_swipe_slap" &&
            !this._pinchGesture &&
            sampleMs - this._gesture.lastSlapMs >= 140
          ) {
            const spdPx = Math.hypot(rawDx, rawDy) / dt;
            if (spdPx >= 320) {
              const slapPick = this._computeForgivingTouchPick(sx, sy);
              if (slapPick && slapPick.distPx <= 24) {
                this._gesture.lastSlapMs = sampleMs;
                this._sendToolPulseAt(1, sx, sy, slapPick.vertex, this.state.topoEpoch);
                if (this.onGuideAction) this.onGuideAction("poke");
              }
            }
          }
        }

        if (this.pseudoHaptics.enabled) {
          const grabMarker = (this.state.interpMarkers || []).find((m) => m.kind === MARKER_KIND.GRAB);
          const body0 = this.state.currSnap?.bodies?.[0];
          let ext = 0;
          let pullDirX = 0;
          let pullDirY = 0;
          let frost = 0;
          let glue = 0;
          const grabActive = Boolean(grabMarker && (this.buttons & BTN.ACT) && this._wireTool === 0);
          let pointerSpeedWorld = 0;
          if (grabActive) {
            ext = Math.hypot(
              grabMarker.target[0] - grabMarker.point[0],
              grabMarker.target[1] - grabMarker.point[1],
              grabMarker.target[2] - grabMarker.point[2]
            );
            const sp = this.scene.projectToScreen(grabMarker.point[0], grabMarker.point[1], grabMarker.point[2]);
            const st = this.scene.projectToScreen(grabMarker.target[0], grabMarker.target[1], grabMarker.target[2]);
            pullDirX = st.x - sp.x;
            pullDirY = st.y - sp.y;
            const fg = this._sampleLocalFrostGlue(grabMarker.point);
            frost = fg.frost;
            glue = fg.glue;

            // Estimate real world pointer speed on the drag plane so fast mouse & touch yanks bypass lag
            const pRay = this.scene.getRayFromClientPoint(sx, sy);
            const prevRay = this.scene.getRayFromClientPoint(sx - rawDx, sy - rawDy);
            const wCurr = this.scene.intersectViewPlane(pRay, grabMarker.point, this.depthOffset);
            const wPrev = this.scene.intersectViewPlane(prevRay, grabMarker.point, this.depthOffset);
            if (wCurr && wPrev) {
              pointerSpeedWorld =
                Math.hypot(wCurr[0] - wPrev[0], wCurr[1] - wPrev[1], wCurr[2] - wPrev[2]) / dt;
            }

            // Estimate live body resistance ratio from grab spring extension vs held-point travel
            if (!this._grabStartPoint) {
              this._grabStartPoint = [grabMarker.point[0], grabMarker.point[1], grabMarker.point[2]];
              this._grabStartTarget = [grabMarker.target[0], grabMarker.target[1], grabMarker.target[2]];
            } else {
              const pointTravel = Math.hypot(
                grabMarker.point[0] - this._grabStartPoint[0],
                grabMarker.point[1] - this._grabStartPoint[1],
                grabMarker.point[2] - this._grabStartPoint[2]
              );
              if (ext > 0.02 && pointTravel > 0.015) {
                // Higher spring extension per unit body travel => stiffer body response at grab point
                const rawK = ext / (pointTravel + 0.04);
                this._grabStiffnessRatio = Math.max(0.82, Math.min(1.28, 0.85 + rawK * 0.45));
              }
            }
          } else {
            this._grabStartPoint = null;
            this._grabStartTarget = null;
            this._grabStiffnessRatio = 1.0;
          }
          const ph = this.pseudoHaptics.step({
            dx: rawDx,
            dy: rawDy,
            dt,
            grabActive,
            extension: ext,
            pullDirX,
            pullDirY,
            tearProgress: body0?.tear_progress || 0,
            frost,
            glue,
            preset: body0?.preset ?? 1,
            stiffnessRatio: this._grabStiffnessRatio,
            pointerSpeedWorld,
          });
          this._lastHapticOut = ph;
          if (grabActive || ph.isSnapping) {
            this._virtualClientX += ph.dx;
            this._virtualClientY += ph.dy;
            // Fast yank/flick (mouse OR touch): shrink virtual cursor lag to ~0 so server gets full speed
            if (ph.flickBypass > 0) {
              const snapAlpha = ph.flickBypass >= 0.95 ? 1.0 : ph.flickBypass * 0.85;
              this._virtualClientX += (sx - this._virtualClientX) * snapAlpha;
              this._virtualClientY += (sy - this._virtualClientY) * snapAlpha;
            }
          } else {
            this._virtualClientX = sx;
            this._virtualClientY = sy;
          }
        } else {
          this._virtualClientX = sx;
          this._virtualClientY = sy;
          this._lastHapticOut = null;
        }
      }

      this._updateLocalCursor();
      this._sendNow();
    });

    const handlePointerUp = (ev) => {
      // ---- Touch up / cancel ----
      if (ev.pointerType === "touch") {
        const tracked = this._activeTouches.get(ev.pointerId);
        if (!tracked) return;
        this._activeTouches.delete(ev.pointerId);

        if (this._pinchGesture) {
          if (this._activeTouches.size < 2) {
            this._pinchGesture = null;
            this.camDragMode = null;
            for (const rem of this._activeTouches.values()) {
              rem.consumedByCamera = true;
            }
          }
          return;
        }

        if (tracked.consumedByCamera) {
          if (this._activeTouches.size === 0) {
            this.pointerInside = false;
            this.scene.setPointerRay(null, null);
            this._updateLocalCursor();
          }
          return;
        }

        // Secondary finger lifting MUST NOT break primary finger's active grab
        if (this.activePointerId !== null && ev.pointerId !== this.activePointerId) {
          return;
        }

        const isCancel = ev.type === "pointercancel";
        if (this._slingshot) {
          this._finishSlingshot(ev.clientX, ev.clientY, isCancel);
          this.activePointerId = null;
          if (this._activeTouches.size === 0) {
            this.pointerInside = false;
            this.scene.setPointerRay(null, null);
          }
          this._updateLocalCursor();
          return;
        }
        if (this._strike) {
          this._endStrike(isCancel);
          this.activePointerId = null;
          if (this._activeTouches.size === 0) {
            this.pointerInside = false;
            this.scene.setPointerRay(null, null);
          }
          this._updateLocalCursor();
          return;
        }
        const nowMs = performance.now();
        this.lastClientX = ev.clientX;
        this.lastClientY = ev.clientY;
        this.modifiers = this._readModifiers(ev);

        const g = this._gesture;
        this._gesture = null;
        if (g) {
          const endMove = Math.hypot(ev.clientX - g.startX, ev.clientY - g.startY);
          if (endMove > g.maxMovePx) g.maxMovePx = endMove;
        }

        if (this.buttons & BTN.ACT) {
          const durationMs = g ? nowMs - g.downMs : 9999;
          const maxMovePx = g ? g.maxMovePx : 9999;
          const outcome = g
            ? decidePointerUpOutcome({
                downMode: g.downMode,
                durationMs,
                maxMovePx,
                isCancel,
              })
            : "release_grab";

          if (outcome === "poke" && g) {
            // Release grab cleanly first (never stuck!), then send crisp tap poke
            this.buttons = 0;
            this.activePointerId = null;
            this._touchPickedBody = false;
            this._touchTrail.length = 0;
            this.pseudoHaptics.onGrabEnd();
            this._sendNow();
            this._wireTool = this.activeTool;
            this._sendToolPulseAt(1, g.startX, g.startY, g.tapPickVertex, g.tapPickEpoch);
            if (this.onGuideAction) this.onGuideAction("poke");
            if (this._activeTouches.size === 0) {
              this.pointerInside = false;
              this.scene.setPointerRay(null, null);
            }
            this._updateLocalCursor();
            return;
          }

          if (outcome === "place_nail" && g) {
            this.buttons = 0;
            this.activePointerId = null;
            this._touchPickedBody = false;
            this._touchTrail.length = 0;
            this.pseudoHaptics.onGrabEnd();
            this._sendNow();
            this._wireTool = this.activeTool;
            this._sendToolPulseAt(2, g.startX, g.startY, g.tapPickVertex, g.tapPickEpoch);
            if (this._activeTouches.size === 0) {
              this.pointerInside = false;
              this.scene.setPointerRay(null, null);
            }
            this._updateLocalCursor();
            return;
          }

          if (outcome === "remove_nail" && g && g.nailTarget) {
            this.buttons = 0;
            this.activePointerId = null;
            this._touchPickedBody = false;
            this._touchTrail.length = 0;
            this.pseudoHaptics.onGrabEnd();
            this._sendNow();
            this._wireTool = this.activeTool;
            const sp = this.scene.projectToScreen(g.nailTarget[0], g.nailTarget[1], g.nailTarget[2]);
            this._sendToolPulseAt(
              2,
              sp && Number.isFinite(sp.x) ? sp.x : g.startX,
              sp && Number.isFinite(sp.y) ? sp.y : g.startY,
              0xffffffff,
              this.state.topoEpoch
            );
            if (this._activeTouches.size === 0) {
              this.pointerInside = false;
              this.scene.setPointerRay(null, null);
            }
            this._updateLocalCursor();
            return;
          }

          let flickSpeed = 0;
          if (!isCancel && this._wireTool === 0) {
            this._recordTouchTrail(nowMs, ev.clientX, ev.clientY);
            const flick = computeTouchFlickVelocity(this._touchTrail, 75);
            flickSpeed = flick.speed;
            if (flick.speed > 450) {
              // Lead release target slightly along the real flick velocity so quick thumb flicks soar
              const leadSec = 0.022;
              const maxLeadPx = 96;
              let lx = flick.vx * leadSec;
              let ly = flick.vy * leadSec;
              const lm = Math.hypot(lx, ly);
              if (lm > maxLeadPx) {
                lx *= maxLeadPx / lm;
                ly *= maxLeadPx / lm;
              }
              this.lastClientX = ev.clientX + lx;
              this.lastClientY = ev.clientY + ly;
            }
          }
          const wasGrabbingBody = this._touchPickedBody && this._wireTool === 0;
          this._virtualClientX = this.lastClientX;
          this._virtualClientY = this.lastClientY;
          this.buttons &= ~BTN.ACT;
          this.activePointerId = null;
          this._touchPickedBody = false;
          this._touchTrail.length = 0;
          this.pseudoHaptics.onGrabEnd();
          this._grabStartPoint = null;
          this._grabStartTarget = null;
          this._grabStiffnessRatio = 1.0;
          if (this._activeTouches.size === 0) {
            this.pointerInside = false;
            this.scene.setPointerRay(null, null);
          }
          this._sendNow();
          this._wireTool = this.activeTool;
          this._updateLocalCursor();

          if (!isCancel && wasGrabbingBody && (flickSpeed >= 260 || (maxMovePx >= 60 && durationMs <= 600))) {
            if (this.onGuideAction) this.onGuideAction("flick");
          }

          // Double-tap on empty space returns to the default fitted camera view
          if (
            !isCancel &&
            g &&
            g.downMode === "empty_or_swipe_slap" &&
            g.lastSlapMs === 0 &&
            isQuickTap({ durationMs, maxMovePx })
          ) {
            if (isEmptyDoubleTap({ nowMs, x: ev.clientX, y: ev.clientY, prevTap: this._lastEmptyTap })) {
              this._lastEmptyTap = null;
              this.scene.setCameraPreset("default");
              if (this.onCameraReset) this.onCameraReset();
            } else {
              this._lastEmptyTap = { tMs: nowMs, x: ev.clientX, y: ev.clientY };
            }
          } else if (g && g.downMode !== "empty_or_swipe_slap") {
            this._lastEmptyTap = null;
          }
        } else {
          this.activePointerId = null;
          this._touchPickedBody = false;
          this._wireTool = this.activeTool;
          this._touchTrail.length = 0;
          if (this._activeTouches.size === 0) {
            this.pointerInside = false;
            this.scene.setPointerRay(null, null);
            this._updateLocalCursor();
          }
        }
        return;
      }

      // ---- Mouse / pen up ----
      this.lastClientX = ev.clientX;
      this.lastClientY = ev.clientY;
      this.modifiers = this._readModifiers(ev);

      if (this.camDragMode && (ev.button === 1 || ev.button === 0)) {
        this.camDragMode = null;
        return;
      }

      if (this._slingshot && (ev.button === 0 || ev.type === "pointercancel")) {
        this._finishSlingshot(ev.clientX, ev.clientY, ev.type === "pointercancel");
        if (this.activePointerId === ev.pointerId) {
          this.activePointerId = null;
        }
        this._updateLocalCursor();
        return;
      }

      if (this._strike && (ev.button === 0 || ev.type === "pointercancel")) {
        this._endStrike(ev.type === "pointercancel");
        if (this.activePointerId === ev.pointerId) {
          this.activePointerId = null;
        }
        this._updateLocalCursor();
        return;
      }

      const nowMs = performance.now();
      const g = this._gesture;
      this._gesture = null;
      if (g) {
        const endMove = Math.hypot(ev.clientX - g.startX, ev.clientY - g.startY);
        if (endMove > g.maxMovePx) g.maxMovePx = endMove;
      }

      let changed = false;
      if (ev.button === 0 && (this.buttons & BTN.ACT)) {
        const durationMs = g ? nowMs - g.downMs : 9999;
        const maxMovePx = g ? g.maxMovePx : 9999;
        const outcome = g
          ? decidePointerUpOutcome({
              downMode: g.downMode,
              durationMs,
              maxMovePx,
              isCancel: ev.type === "pointercancel",
            })
          : "release_grab";

        this.buttons &= ~BTN.ACT;
        changed = true;

        if (this.activePointerId === ev.pointerId) {
          this.activePointerId = null;
        }
        this.pseudoHaptics.onGrabEnd();
        this._grabStartPoint = null;
        this._grabStartTarget = null;
        this._grabStiffnessRatio = 1.0;
        if (this.pseudoHaptics.snapTimer <= 0) {
          this._virtualClientX = ev.clientX;
          this._virtualClientY = ev.clientY;
        }
        const wasGrabbingBody = this._touchPickedBody && this._wireTool === 0;
        this._touchPickedBody = false;
        this._sendNow();
        this._wireTool = this.activeTool;

        if (outcome === "poke" && g) {
          this._sendToolPulseAt(1, g.startX, g.startY, g.tapPickVertex, g.tapPickEpoch);
          if (this.onGuideAction) this.onGuideAction("poke");
        } else if (outcome === "place_nail" && g) {
          this._sendToolPulseAt(2, g.startX, g.startY, 0xffffffff, this.state.topoEpoch);
        } else if (outcome === "remove_nail" && g && g.nailTarget) {
          const sp = this.scene.projectToScreen(g.nailTarget[0], g.nailTarget[1], g.nailTarget[2]);
          this._sendToolPulseAt(
            2,
            sp && Number.isFinite(sp.x) ? sp.x : g.startX,
            sp && Number.isFinite(sp.y) ? sp.y : g.startY,
            0xffffffff,
            this.state.topoEpoch
          );
        } else if (wasGrabbingBody && maxMovePx >= 60 && durationMs <= 600) {
          if (this.onGuideAction) this.onGuideAction("flick");
        }
        this._updateLocalCursor();
        return;
      } else if (ev.button === 2 && (this.buttons & BTN.CANCEL)) {
        this.buttons &= ~BTN.CANCEL;
        changed = true;
      }
      if (changed) {
        if (this.activePointerId === ev.pointerId) {
          this.activePointerId = null;
        }
        this.pseudoHaptics.onGrabEnd();
        this._grabStartPoint = null;
        this._grabStartTarget = null;
        this._grabStiffnessRatio = 1.0;
        this._wireTool = this.activeTool;
        if (this.pseudoHaptics.snapTimer <= 0) {
          this._virtualClientX = ev.clientX;
          this._virtualClientY = ev.clientY;
        }
        this._sendNow();
        this._updateLocalCursor();
      }
    };

    c.addEventListener("pointerup", handlePointerUp);
    c.addEventListener("pointercancel", handlePointerUp);
    window.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointercancel", handlePointerUp);

    c.addEventListener("pointerleave", () => {
      if (this.buttons === 0 && !this.camDragMode) {
        this.pointerInside = false;
        this.scene.setPointerRay(null, null);
        this._updateLocalCursor();
      }
    });

    c.addEventListener("lostpointercapture", (ev) => {
      // Only release if the lost capture belongs to the active grabbing pointer or camera drag
      if (
        ev.pointerId !== undefined &&
        this.activePointerId !== null &&
        ev.pointerId !== this.activePointerId &&
        !this.camDragMode
      ) {
        return;
      }
      this.releaseAll();
    });

    c.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        if (this.buttons & BTN.ACT) {
          // Wheel while acting adjusts depth_offset along cam_forward (§3.1)
          const step = ev.deltaY > 0 ? -0.06 : 0.06;
          this.depthOffset = Math.max(-3.0, Math.min(3.0, this.depthOffset + step));
          this._sendNow();
          this._updateLocalCursor();
        } else {
          this.scene.zoomBy(ev.deltaY);
          this._updateLocalCursor();
        }
      },
      { passive: false }
    );

    // §3.1: On window blur, pagehide, or backgrounding, immediately release buttons
    window.addEventListener("blur", () => {
      this.releaseAll();
      this._actsOff();
    });
    window.addEventListener("pagehide", () => {
      this.releaseAll();
      this._actsOff();
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        this.releaseAll();
        this._actsOff();
      }
    });

    // Keyboard modifiers & handy shortcuts
    window.addEventListener("keydown", (ev) => {
      if (this.onUserGesture) this.onUserGesture();
      const nextMods = this._readModifiers(ev);
      if (nextMods !== this.modifiers) {
        this.modifiers = nextMods;
        if (this.buttons !== 0) this._sendNow();
      }
      if (ev.target && (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA")) {
        return;
      }
      if (ev.key === "F3" || ev.key === "`") {
        ev.preventDefault();
        if (this.onShortcut) this.onShortcut("toggle_debug");
      } else if (ev.key === "F1" || ev.key === "?") {
        ev.preventDefault();
        if (this.onShortcut) this.onShortcut("toggle_help");
      } else if ((ev.key === "n" || ev.key === "N") && this._wireTool === 0 && (this.buttons & BTN.ACT)) {
        // Desktop shortcut: while Hand holds Boop in the air, press N to nail that held point in place!
        ev.preventDefault();
        const pick = this._computeForgivingTouchPick(this.lastClientX, this.lastClientY);
        this.buttons = 0;
        this._sendNow();
        this._sendToolPulseAt(2, this.lastClientX, this.lastClientY, pick ? pick.vertex : 0xffffffff, this.state.topoEpoch);
        this._updateLocalCursor();
      } else if (this._actKeyDown(ev)) {
        ev.preventDefault(); // an act of his body, while the Hand holds him (below)
      } else if (ev.code === "KeyD" && !ev.ctrlKey && !ev.altKey && !ev.metaKey) {
        // The air key: hold to puff Boop up, release to blow the air out (server/body2_air.py)
        ev.preventDefault();
        if (!this._airDown) {
          this._airDown = true;
          this.connection.sendCommand({ cmd: "air_puff", on: true });
        }
      } else if (ev.key === "r" || ev.key === "R") {
        if (this.onShortcut) this.onShortcut("reset");
      } else if (ev.key === "m" || ev.key === "M") {
        if (this.onShortcut) this.onShortcut("toggle_mute");
      } else if (ev.key === "s" || ev.key === "S") {
        if (this.onShortcut) this.onShortcut("toggle_settings");
      } else if (ev.key === "l" || ev.key === "L") {
        if (this.onShortcut) this.onShortcut("replay_hit");
      } else if (ev.key === "1" || ev.key === "2" || ev.key === "3" || ev.key === "4") {
        if (this.onShortcut) this.onShortcut("preset", Number(ev.key) - 1);
      } else if ((ev.key === "[" || ev.key === "]") && !ev.defaultPrevented && isPropTool(this.activeTool)) {
        // [ and ]: a smaller or a bigger prop (the room builder takes these keys for a selected piece)
        ev.preventDefault();
        this.stepPropSize(ev.key === "]" ? 1 : -1);
      } else if (ev.key === "Escape") {
        this.pseudoHaptics.onEscape();
        this._virtualClientX = this.lastClientX;
        this._virtualClientY = this.lastClientY;
        if (this.buttons !== 0) {
          this.buttons = BTN.CANCEL;
          this._sendNow();
          this.buttons = 0;
          this._sendNow();
          this._updateLocalCursor();
        } else if (this.onShortcut) {
          this.onShortcut("escape");
        }
      } else if (!ev.ctrlKey && !ev.altKey && !ev.metaKey) {
        const k = ev.key.toLowerCase();
        const keyToTool = {
          q: 0, // grab
          w: 1, // poke
          e: 2, // pin
          b: 3, // ball
          c: 4, // crate
          v: 5, // bowling_ball
          t: 6, // bat
          i: 7, // gravity_flip
          o: 8, // zero_g
          u: 9, // slow_motion
          f: 10, // fan
          x: 11, // vortex
          z: 12, // freeze_ray
          a: 13, // soften_ray
          g: 14, // sticky
          k: 15, // blade
          p: 16, // shockwave
          h: 17, // heal
        };
        if (Object.prototype.hasOwnProperty.call(keyToTool, k)) {
          if (this.onShortcut) this.onShortcut("tool", keyToTool[k]);
        }
      }
    });

    window.addEventListener("keyup", (ev) => {
      const nextMods = this._readModifiers(ev);
      if (nextMods !== this.modifiers) {
        this.modifiers = nextMods;
        if (this.buttons !== 0) this._sendNow();
      }
      const act = ACT_KEYS[ev.code];
      if (act && this._acts.delete(act)) this.connection.sendCommand({ cmd: "range_act", act, on: false });
      if (ev.code === "KeyD") this._airOff();
    });
  }

  /**
   * Boop's acts in the room (server/range_acts.py). While the Hand holds him, the A key curls him
   * and the S key braces him. The key holds the act after the throw. Its release lets him go:
   * pressed on a surface, he pops off it. With no Boop in the Hand these keys keep their own jobs.
   */
  _actKeyDown(ev) {
    const act = ACT_KEYS[ev.code];
    if (!act || ev.ctrlKey || ev.altKey || ev.metaKey) return false;
    if (this._acts.has(act)) return true; // (the key repeats)
    const holds = this._wireTool === 0 && (this.buttons & BTN.ACT) !== 0;
    if (!holds && this._acts.size === 0) return false;
    this._acts.add(act);
    this.connection.sendCommand({ cmd: "range_act", act, on: true });
    return true;
  }

  /** Each act key up (the window lost the keys). The air key too. */
  _actsOff() {
    for (const act of this._acts) this.connection.sendCommand({ cmd: "range_act", act, on: false });
    this._acts.clear();
    this._airOff();
  }

  /** The air key up: Boop blows the air out. */
  _airOff() {
    if (!this._airDown) return;
    this._airDown = false;
    this.connection.sendCommand({ cmd: "air_puff", on: false });
  }

  _getActiveClientPoint() {
    const useVirtual =
      this.pseudoHaptics.enabled &&
      (((this.buttons & BTN.ACT) !== 0 && this._wireTool === 0) || this.pseudoHaptics.snapTimer > 0);
    return useVirtual
      ? [this._virtualClientX, this._virtualClientY]
      : [this.lastClientX, this.lastClientY];
  }

  _sendNow() {
    const [cx, cy] = this._getActiveClientPoint();
    const ray = this.scene.getRayFromClientPoint(cx, cy);
    this.connection.sendInput({
      ray_origin: ray.origin,
      ray_dir: ray.dir,
      cam_forward: ray.camForward,
      depth_offset: this.depthOffset,
      buttons: this.buttons,
      modifiers: this.modifiers,
      tool: this._wireTool,
      view_frame: this.state.drawnFrame,
      pick_vertex: this._pendingPickVertex,
      pick_epoch: this._pendingPickVertex !== 0xffffffff ? this._pendingPickEpoch : this.state.topoEpoch,
    });
  }

  _updateLocalCursor() {
    if (!this.pointerInside || this.camDragMode) {
      this.scene.updateLocalCursor(false, null, false, this.activeTool, this.modifiers);
      this.lastCursorWorldPos = null;
      this.lastCursorVel[0] = 0;
      this.lastCursorVel[1] = 0;
      this.lastCursorVel[2] = 0;
      return;
    }
    const [cx, cy] = this._getActiveClientPoint();
    const ray = this.scene.getRayFromClientPoint(cx, cy);
    this.scene.setPointerRay(ray.origin, ray.dir);
    const planePoint = this._viewTarget();
    const rawHit = this.scene.intersectViewPlane(ray, planePoint, this.depthOffset);
    const acting = (this.buttons & BTN.ACT) !== 0;
    const rMin = this.scene.roomMin || [-1.2, 0.0, -0.8];
    const rMax = this.scene.roomMax || [1.2, 1.5, 0.8];
    let hit = rawHit;
    let visible = Boolean(rawHit);
    if (rawHit) {
      const outside =
        rawHit[0] < rMin[0] || rawHit[0] > rMax[0] ||
        rawHit[1] < rMin[1] || rawHit[1] > rMax[1] ||
        rawHit[2] < rMin[2] || rawHit[2] > rMax[2];
      if (outside && !acting) {
        // Never draw a 3D tool cursor icon floating outside the room walls
        visible = false;
      } else {
        const pad = 0.04;
        hit = [
          Math.max(rMin[0] + pad, Math.min(rMax[0] - pad, rawHit[0])),
          Math.max(rMin[1] + pad, Math.min(rMax[1] - pad, rawHit[1])),
          Math.max(rMin[2] + pad, Math.min(rMax[2] - pad, rawHit[2])),
        ];
      }
    }
    if (hit && visible) {
      const nowMs = performance.now();
      if (this.lastCursorWorldPos && this._lastCursorTimeMs > 0) {
        const dt = Math.max(0.004, Math.min(0.1, (nowMs - this._lastCursorTimeMs) * 0.001));
        this.lastCursorVel[0] = (hit[0] - this.lastCursorWorldPos[0]) / dt;
        this.lastCursorVel[1] = (hit[1] - this.lastCursorWorldPos[1]) / dt;
        this.lastCursorVel[2] = (hit[2] - this.lastCursorWorldPos[2]) / dt;
      }
      this.lastCursorWorldPos = [hit[0], hit[1], hit[2]];
      this._lastCursorTimeMs = nowMs;
    } else {
      this.lastCursorWorldPos = null;
    }
    this.scene.updateLocalCursor(
      visible,
      visible ? hit : null,
      acting,
      this.activeTool,
      this.modifiers
    );
  }
}
