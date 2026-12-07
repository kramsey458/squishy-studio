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

import { BTN, MOD } from "./protocol.js";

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

    this._bindEvents();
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
        this._sendNow();
        this._updateLocalCursor();
      }
    });

    c.addEventListener("pointermove", (ev) => {
      this.pointerInside = true;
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
        this._updateLocalCursor();
        return;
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

  _sendNow() {
    const ray = this.scene.getRayFromClientPoint(this.lastClientX, this.lastClientY);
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
      return;
    }
    const ray = this.scene.getRayFromClientPoint(this.lastClientX, this.lastClientY);
    this.scene.setPointerRay(ray.origin, ray.dir);
    const planePoint = [this.scene.camTarget.x, this.scene.camTarget.y, this.scene.camTarget.z];
    const hit = this.scene.intersectViewPlane(ray, planePoint, this.depthOffset);
    this.scene.updateLocalCursor(
      Boolean(hit),
      hit,
      (this.buttons & BTN.ACT) !== 0,
      this.activeTool,
      this.modifiers
    );
  }
}
