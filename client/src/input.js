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

import { BODY_FLAG, BTN, MARKER_KIND, MOD } from "./protocol.js";
import { PseudoHapticsController } from "./pseudo_haptics.js";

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

    this.activeTool = 0; // grab
    this.buttons = 0;
    this.modifiers = 0;
    this.depthOffset = 0;
    this.pointerInside = false;
    this.lastClientX = window.innerWidth * 0.5;
    this.lastClientY = window.innerHeight * 0.5;
    this.activePointerId = null;

    // Local camera drag state
    this.camDragMode = null; // null | "orbit" | "pan"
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
    this.activeTool = toolId;
    this._updateLocalCursor();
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

    c.addEventListener("pointerdown", (ev) => {
      if (this.onUserGesture) this.onUserGesture();
      this.pointerInside = true;
      this.lastClientX = ev.clientX;
      this.lastClientY = ev.clientY;
      this.modifiers = this._readModifiers(ev);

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
        this.depthOffset = 0;
        this.buttons |= BTN.ACT;
        this.activePointerId = ev.pointerId;
        this._virtualClientX = ev.clientX;
        this._virtualClientY = ev.clientY;
        this._lastMoveMs = performance.now();
        this._grabStartPoint = null;
        this._grabStartTarget = null;
        this._grabStiffnessRatio = 1.0;
        if (this.activeTool === 0) {
          this._pendingGrabProbe = {
            pressMs: this._lastMoveMs,
            pressFrame: this.state.drawnFrame,
            pressRaf: this._rafCounter,
          };
        }
        try {
          c.setPointerCapture(ev.pointerId);
        } catch {
          // ignore
        }
        this._sendNow();
        this._updateLocalCursor();
      } else if (ev.button === 2) {
        this.buttons |= BTN.CANCEL;
        this.buttons &= ~BTN.ACT;
        this.depthOffset = 0;
        this.pseudoHaptics.onEscape();
        this._virtualClientX = ev.clientX;
        this._virtualClientY = ev.clientY;
        this._sendNow();
        this._updateLocalCursor();
      }
    });

    c.addEventListener("pointermove", (ev) => {
      this.pointerInside = true;
      const rawDx = ev.clientX - this.lastClientX;
      const rawDy = ev.clientY - this.lastClientY;
      this.lastClientX = ev.clientX;
      this.lastClientY = ev.clientY;
      this.modifiers = this._readModifiers(ev);

      if (this.camDragMode) {
        const dx = ev.clientX - this.camLastX;
        const dy = ev.clientY - this.camLastY;
        this.camLastX = ev.clientX;
        this.camLastY = ev.clientY;
        if (this.camDragMode === "pan") {
          this.scene.panBy(dx, dy);
        } else {
          this.scene.orbitBy(dx, dy);
        }
        this._virtualClientX = ev.clientX;
        this._virtualClientY = ev.clientY;
        this._updateLocalCursor();
        return;
      }

      const nowMs = performance.now();
      const dt = Math.min(0.1, Math.max(1e-3, (nowMs - this._lastMoveMs) * 0.001));
      this._lastMoveMs = nowMs;

      if (this.pseudoHaptics.enabled) {
        const grabMarker = (this.state.interpMarkers || []).find((m) => m.kind === MARKER_KIND.GRAB);
        const body0 = this.state.currSnap?.bodies?.[0];
        let ext = 0;
        let pullDirX = 0;
        let pullDirY = 0;
        let frost = 0;
        let glue = 0;
        const grabActive = Boolean(grabMarker && (this.buttons & BTN.ACT) && this.activeTool === 0);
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
        });
        this._lastHapticOut = ph;
        if (grabActive || ph.isSnapping) {
          this._virtualClientX += ph.dx;
          this._virtualClientY += ph.dy;
        } else {
          this._virtualClientX = ev.clientX;
          this._virtualClientY = ev.clientY;
        }
      } else {
        this._virtualClientX = ev.clientX;
        this._virtualClientY = ev.clientY;
        this._lastHapticOut = null;
      }

      this._updateLocalCursor();
      this._sendNow();
    });

    const handlePointerUp = (ev) => {
      this.lastClientX = ev.clientX;
      this.lastClientY = ev.clientY;
      this.modifiers = this._readModifiers(ev);

      if (this.camDragMode && (ev.button === 1 || ev.button === 0)) {
        this.camDragMode = null;
        return;
      }

      let changed = false;
      if (ev.button === 0 && (this.buttons & BTN.ACT)) {
        this.buttons &= ~BTN.ACT;
        changed = true;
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
        if (this.pseudoHaptics.snapTimer <= 0) {
          this._virtualClientX = ev.clientX;
          this._virtualClientY = ev.clientY;
        }
        this._sendNow();
        this._updateLocalCursor();
      }
    };

    c.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointerup", handlePointerUp);

    c.addEventListener("pointerleave", () => {
      if (this.buttons === 0 && !this.camDragMode) {
        this.pointerInside = false;
        this.scene.setPointerRay(null, null);
        this._updateLocalCursor();
      }
    });

    c.addEventListener("lostpointercapture", () => {
      if (this.camDragMode) {
        this.camDragMode = null;
      }
      this.pseudoHaptics.onBlur();
      this._virtualClientX = this.lastClientX;
      this._virtualClientY = this.lastClientY;
      if (this.buttons !== 0) {
        this.buttons = 0;
        this.depthOffset = 0;
        this._sendNow();
        this._updateLocalCursor();
      }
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

    // §3.1: On window blur send buttons = 0
    window.addEventListener("blur", () => {
      this.camDragMode = null;
      this.pseudoHaptics.onBlur();
      this._virtualClientX = this.lastClientX;
      this._virtualClientY = this.lastClientY;
      if (this.buttons !== 0) {
        this.buttons = 0;
        this.depthOffset = 0;
        this._sendNow();
        this._updateLocalCursor();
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
    });
  }

  _getActiveClientPoint() {
    const useVirtual =
      this.pseudoHaptics.enabled &&
      (((this.buttons & BTN.ACT) !== 0 && this.activeTool === 0) || this.pseudoHaptics.snapTimer > 0);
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
      tool: this.activeTool,
      view_frame: this.state.drawnFrame,
      pick_vertex: 0xffffffff,
      pick_epoch: this.state.topoEpoch,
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
    const planePoint = [this.scene.camTarget.x, this.scene.camTarget.y, this.scene.camTarget.z];
    const hit = this.scene.intersectViewPlane(ray, planePoint, this.depthOffset);
    if (hit) {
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
      Boolean(hit),
      hit,
      (this.buttons & BTN.ACT) !== 0,
      this.activeTool,
      this.modifiers
    );
  }
}
