/**
 * Progression & settings HUD, tiered tool palette, world-state indicators,
 * help overlay, loading/connection overlays, and debug telemetry HUD
 * (§1.6, §2.1, §2.6, §2.7, §2.8, §2.9, §3.2).
 */

import {
  CONTROL_META,
  FirstPlayGuideController,
  getControlMeta,
  getLockedToolHint,
  getToolHint,
  getToolLabel,
  isToolMergedOutOfPalette,
} from "./controls_logic.js";
import { createIconSvg } from "./tool_icons.js";

export const TOOL_LABELS = Object.freeze(
  Object.fromEntries(Object.values(CONTROL_META).map((m) => [m.name, m.label]))
);

export const TOOL_SHORTCUTS = Object.freeze({
  grab: "Q",
  poke: "W",
  pin: "E",
  ball: "B",
  crate: "C",
  bowling_ball: "V",
  bat: "T",
  gravity_flip: "I",
  zero_g: "O",
  slow_motion: "U",
  fan: "F",
  vortex: "X",
  freeze_ray: "Z",
  soften_ray: "A",
  sticky: "G",
  blade: "K",
  shockwave: "P",
  heal: "H",
});

const PRESET_SWATCH = {
  0: "#38d9a9",
  1: "#ff7f5c",
  2: "#4f86f7",
  3: "#f0be67",
};

const REPLY_ERROR_TEXT = {
  locked: "Locked toy — keep playing or enable Sandbox",
  range: "Setting value out of allowed range",
  busy: "Physics busy — try again in a moment",
  test_off: "Test commands are disabled on this server",
  unknown: "Unknown command",
};

export class HudController {
  /**
   * @param {{
   *   onSelectTool: (tool: any) => void,
   *   onSelectPreset: (presetId: number) => void,
   *   onCommand: (payload: Record<string, unknown>) => void,
   *   onToggleDebug: (on: boolean) => void,
   *   onAudioToggleMute?: () => void,
   *   onAudioVolume?: (vol: number) => void,
   *   onAudioMoreSounds?: (on: boolean) => void,
   *   onAudioUnlock?: () => void,
   *   onTakeControl: () => void,
   *   onRetry: () => void,
   * }} callbacks
   */
  constructor(callbacks) {
    this.cb = callbacks;
    this.uiRoot = document.getElementById("hud-root");
    this.dockRow = document.getElementById("dock-row");
    this.toolBar = document.getElementById("tool-bar");
    this.toolScrollLeft = document.getElementById("tool-scroll-left");
    this.toolScrollRight = document.getElementById("tool-scroll-right");
    this.presetBar = document.getElementById("preset-bar");
    this.settingsPresetBar = document.getElementById("settings-preset-bar");
    this.connBadge = document.getElementById("conn-badge");
    this.debugPanel = document.getElementById("debug-panel");
    this.debugPre = document.getElementById("debug-pre");
    this.debugBtn = document.getElementById("btn-debug");
    this.sandboxBtn = document.getElementById("btn-sandbox");
    this.settingsBtn = document.getElementById("btn-settings");
    this.settingsPanel = document.getElementById("settings-panel");
    this.settingsCloseBtn = document.getElementById("btn-settings-close");
    this.helpBtn = document.getElementById("btn-help");
    this.helpOverlay = document.getElementById("help-overlay");
    this.helpCloseBtn = document.getElementById("btn-help-close");

    this.resetBtn = document.getElementById("btn-reset");
    this.clearPinsBtn = document.getElementById("btn-clear-pins");
    this.setResetBtn = document.getElementById("btn-set-reset");
    this.setClearPropsBtn = document.getElementById("btn-clear-props");
    this.setClearPinsBtn = document.getElementById("btn-set-clear-pins");
    this.setClearToolsBtn = document.getElementById("btn-clear-tools");

    this.toughnessSlider = document.getElementById("set-toughness");
    this.toughnessValEl = document.getElementById("set-toughness-val");
    this.setReflexesCheck = document.getElementById("set-reflexes");
    this.setSandboxCheck = document.getElementById("set-sandbox");
    this.setTouchOrbitCheck = document.getElementById("set-touch-orbit");
    this.setDebugCheck = document.getElementById("set-debug");

    // On-screen camera rail (Zoom In / Zoom Out / Fit)
    this.camControls = document.getElementById("cam-controls");
    this.camZoomInBtn = document.getElementById("btn-cam-zoom-in");
    this.camZoomOutBtn = document.getElementById("btn-cam-zoom-out");
    this.camFitBtn = document.getElementById("btn-cam-fit");

    // Non-blocking 3-step first-play guide
    this.guideEl = document.getElementById("first-play-guide");
    this.guideTextEl = document.getElementById("guide-step-text");
    this.guideSkipBtn = document.getElementById("btn-guide-skip");
    this._guideFinishTimer = null;

    this.audioMuteBtn = document.getElementById("btn-audio-mute");
    this.audioVolumeSlider = document.getElementById("audio-volume");
    this.audioUnlockHint = document.getElementById("audio-unlock-hint");
    this.setAudioMuteBtn = document.getElementById("set-audio-mute");
    this.setAudioVolumeSlider = document.getElementById("set-audio-volume");
    this.setAudioValEl = document.getElementById("set-audio-val");
    this.setAudioMoreCheck = document.getElementById("set-audio-more");

    this.feelIntensitySlider = document.getElementById("set-feel-intensity");
    this.feelValEl = document.getElementById("set-feel-val");
    this.cameraShakeCheck = document.getElementById("set-camera-shake");
    this.reducedMotionCheck = document.getElementById("set-reduced-motion");
    this.replayHitBtn = document.getElementById("btn-replay-hit");
    this.impactVignette = document.getElementById("impact-vignette");
    this._lastVignetteOpacity = -1;
    this._lastVignetteTear = false;

    // Boop Senses HUD switches (all optional-chained so preview.html stays safe)
    this.sensesMasterCheck = document.getElementById("set-senses-master");
    this.sensesSubList = document.getElementById("senses-sub-list");
    this.senseChecks = {
      pseudoHaptics: document.getElementById("set-sense-haptics"),
      modalAudio: document.getElementById("set-sense-modal"),
      vocalTract: document.getElementById("set-sense-vocal"),
      mind: document.getElementById("set-sense-mind"),
      strainWrinkles: document.getElementById("set-sense-wrinkles"),
      skinWaves: document.getElementById("set-sense-waves"),
      phongSkin: document.getElementById("set-sense-phong"),
    };

    this.worldStateBar = document.getElementById("world-state-bar");
    this.badgeGravity = document.getElementById("badge-gravity");
    this.badgeSlowMo = document.getElementById("badge-slowmo");
    this.badgeSecondBody = document.getElementById("badge-second-body");
    this.badgeSandbox = document.getElementById("badge-sandbox");
    this.slowMoVignette = document.getElementById("slowmo-vignette");

    this.toastEl = document.getElementById("notice-toast");
    this.toolHintPill = document.getElementById("tool-hint-pill");
    this._tempHintTimer = null;
    this._isCoarsePointer =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(pointer: coarse)").matches;
    if (this.audioUnlockHint && this._isCoarsePointer) {
      this.audioUnlockHint.textContent = "Tap for sound";
    }
    this.guide = new FirstPlayGuideController({
      storage: (() => {
        try {
          return typeof localStorage !== "undefined" ? localStorage : null;
        } catch {
          return null;
        }
      })(),
      coarse: this._isCoarsePointer,
    });

    // Overlays
    this.loadingOverlay = document.getElementById("loading-overlay");
    this.loadingFill = document.getElementById("loading-fill");
    this.loadingDetail = document.getElementById("loading-detail");
    this.loadingPct = document.getElementById("loading-pct");
    this.busyBanner = document.getElementById("busy-banner");
    this.busyText = document.getElementById("busy-text");
    this.connModal = document.getElementById("conn-modal");
    this.connModalTitle = document.getElementById("conn-modal-title");
    this.connModalBody = document.getElementById("conn-modal-body");
    this.connModalBtn = document.getElementById("conn-modal-btn");

    this.tools = [];
    this.presets = [];
    this.unlockedSet = new Set([0, 1, 2, 3, 4]);
    this.recentUnlocks = new Map(); // toolId -> expiry timestamp
    this.activeToolId = 0;
    // Hooks of the room builder (client/src/room_build.js):
    // toolBarOverride(bar) renders the build tray instead of the tools and returns true;
    // onToolBarRendered(bar) adds to the normal tool bar; toolHintOverride() gives the hint text.
    /** @type {null | ((bar: HTMLElement) => boolean)} */
    this.toolBarOverride = null;
    /** @type {null | ((bar: HTMLElement) => void)} */
    this.onToolBarRendered = null;
    /** @type {null | (() => (string | null))} */
    this.toolHintOverride = null;
    this.activePresetId = 1;
    this.toughness = 1.0;
    this.reflexesOn = true;
    this.touchOrbitOn = false;
    this.sandboxOn = false;
    this.debugOn = false;
    this.settingsOpen = false;
    this.helpOpen = false;
    this.gravityMode = "normal";
    this.timeScale = 1.0;
    this.secondBodyOn = false;
    this.toastTimer = null;
    this.modalAction = "retry";

    this._decorateStaticButtons();
    this._bindButtons();
    this._syncDockSafeArea();
    if (typeof window !== "undefined") {
      window.addEventListener("resize", () => this._syncDockSafeArea());
    }
    if (this.toolBar) {
      this.toolBar.addEventListener("scroll", () => this._updateToolScrollCues(), { passive: true });
    }
    this.toolScrollLeft?.addEventListener("click", () => {
      if (this.toolBar) this.toolBar.scrollBy({ left: -160, behavior: "smooth" });
    });
    this.toolScrollRight?.addEventListener("click", () => {
      if (this.toolBar) this.toolBar.scrollBy({ left: 160, behavior: "smooth" });
    });
    this._renderGuide();
    this._updateToolHint();
  }

  _updateToolScrollCues() {
    if (!this.toolBar || !this.toolScrollLeft || !this.toolScrollRight) return;
    const isLandscapeRail = typeof window !== "undefined" && window.innerHeight <= 460;
    const maxScroll = Math.max(0, this.toolBar.scrollWidth - this.toolBar.clientWidth);
    if (isLandscapeRail || maxScroll <= 6) {
      this.toolScrollLeft.classList.add("hidden");
      this.toolScrollRight.classList.add("hidden");
      return;
    }
    this.toolScrollLeft.classList.toggle("hidden", this.toolBar.scrollLeft <= 4);
    this.toolScrollRight.classList.toggle("hidden", this.toolBar.scrollLeft >= maxScroll - 4);
  }

  _syncDockSafeArea() {
    if (!this.dockRow || typeof window === "undefined") return;
    const isLandscapeRail = window.innerHeight <= 460;
    const isUprightPhone = window.innerWidth < window.innerHeight && window.innerWidth <= 560;
    if (isLandscapeRail) {
      this.dockRow.setAttribute("data-safe-area", "left");
    } else {
      this.dockRow.removeAttribute("data-safe-area");
    }
    if (this.camControls) {
      if (isUprightPhone) {
        this.camControls.removeAttribute("data-safe-area");
      } else {
        this.camControls.setAttribute("data-safe-area", "right");
      }
    }
    if (this.toolBar && isLandscapeRail) {
      this.toolBar.scrollLeft = 0;
    }
    this._updateToolScrollCues();
  }

  _decorateStaticButtons() {
    if (this.resetBtn) {
      this.resetBtn.textContent = "";
      this.resetBtn.append(createIconSvg("reset", "btn-icon"), document.createTextNode("Reset Boop"));
    }
    if (this.settingsBtn) {
      this.settingsBtn.textContent = "";
      this.settingsBtn.append(createIconSvg("settings", "btn-icon"), document.createTextNode("Settings"));
    }
    this._renderSandboxBtn();
    if (this.camZoomInBtn) {
      this.camZoomInBtn.textContent = "";
      const lbl = document.createElement("span");
      lbl.className = "cam-btn-lbl";
      lbl.textContent = "Zoom +";
      this.camZoomInBtn.append(createIconSvg("zoom_in", "cam-icon"), lbl);
    }
    if (this.camZoomOutBtn) {
      this.camZoomOutBtn.textContent = "";
      const lbl = document.createElement("span");
      lbl.className = "cam-btn-lbl";
      lbl.textContent = "Zoom \u2212";
      this.camZoomOutBtn.append(createIconSvg("zoom_out", "cam-icon"), lbl);
    }
    if (this.camFitBtn) {
      this.camFitBtn.textContent = "";
      const lbl = document.createElement("span");
      lbl.className = "cam-btn-lbl cam-fit-lbl";
      lbl.textContent = "Reset View";
      this.camFitBtn.append(createIconSvg("cam_fit", "cam-icon"), lbl);
    }
  }

  _bindButtons() {
    this.resetBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "reset" });
    });
    this.clearPinsBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "clear_pins" });
    });
    this.setResetBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "reset" });
    });
    this.setClearPropsBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "clear_props" });
    });
    this.setClearPinsBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "clear_pins" });
    });
    this.setClearToolsBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "clear_tools" });
    });

    this.setReflexesCheck?.addEventListener("change", (ev) => {
      const on = Boolean(ev.target.checked);
      this.reflexesOn = on;
      this.cb.onCommand({ cmd: "set_reflexes", on });
    });
    this.setTouchOrbitCheck?.addEventListener("change", (ev) => {
      const on = Boolean(ev.target.checked);
      this.touchOrbitOn = on;
      this.cb.onTouchOrbit?.(on);
    });
    this.sandboxBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "set_sandbox", on: !this.sandboxOn });
    });
    this.badgeGravity?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "set_gravity", mode: "normal" });
    });
    this.badgeSlowMo?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "set_time_scale", value: 1.0 });
    });
    this.badgeSecondBody?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "second_body", on: false });
    });
    this.badgeSandbox?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "set_sandbox", on: false });
    });
    this.setSandboxCheck?.addEventListener("change", (ev) => {
      this.cb.onCommand({ cmd: "set_sandbox", on: Boolean(ev.target.checked) });
    });

    this.camZoomInBtn?.addEventListener("click", () => {
      this.camZoomInBtn?.blur?.();
      this.cb.onCameraZoomIn?.();
    });
    this.camZoomOutBtn?.addEventListener("click", () => {
      this.camZoomOutBtn?.blur?.();
      this.cb.onCameraZoomOut?.();
    });
    this.camFitBtn?.addEventListener("click", () => {
      this.camFitBtn?.blur?.();
      this.cb.onCameraFit?.();
    });
    this.guideSkipBtn?.addEventListener("click", () => {
      this.guide.skip();
      this._renderGuide();
    });

    this.debugBtn?.addEventListener("click", () => {
      this.setDebugVisible(!this.debugOn);
    });
    this.setDebugCheck?.addEventListener("change", (ev) => {
      this.setDebugVisible(Boolean(ev.target.checked));
    });

    this.settingsBtn?.addEventListener("click", () => {
      this.setSettingsVisible(!this.settingsOpen);
    });
    this.settingsCloseBtn?.addEventListener("click", () => {
      this.setSettingsVisible(false);
    });

    this.helpBtn?.addEventListener("click", () => {
      this.setHelpVisible(!this.helpOpen);
    });
    this.helpCloseBtn?.addEventListener("click", () => {
      this.setHelpVisible(false);
    });
    this.helpOverlay?.addEventListener("click", (ev) => {
      if (ev.target === this.helpOverlay) {
        this.setHelpVisible(false);
      }
    });

    this.toughnessSlider?.addEventListener("input", (ev) => {
      const val = Number(ev.target.value);
      this.toughness = Math.max(0.7, Math.min(1.2, val));
      if (this.toughnessValEl) {
        this.toughnessValEl.textContent = `${this.toughness.toFixed(2)}\u00d7`;
      }
      this.cb.onCommand({ cmd: "set_toughness", value: Number(this.toughness.toFixed(2)) });
    });

    const onMute = () => {
      this.cb.onAudioUnlock?.();
      this.cb.onAudioToggleMute?.();
    };
    const onVol = (ev) => {
      this.cb.onAudioUnlock?.();
      const val = Number(ev.target.value) / 100;
      this.cb.onAudioVolume?.(val);
    };
    this.audioMuteBtn?.addEventListener("click", onMute);
    this.setAudioMuteBtn?.addEventListener("click", onMute);
    this.audioVolumeSlider?.addEventListener("input", onVol);
    this.setAudioVolumeSlider?.addEventListener("input", onVol);
    this.setAudioMoreCheck?.addEventListener("change", (ev) => {
      this.cb.onAudioUnlock?.();
      this.cb.onAudioMoreSounds?.(Boolean(ev.target.checked));
    });
    this.audioUnlockHint?.addEventListener("click", () => {
      this.cb.onAudioUnlock?.();
    });

    this.feelIntensitySlider?.addEventListener("input", (ev) => {
      const val = Number(ev.target.value) / 100;
      this.cb.onFeelIntensity?.(val);
    });
    this.cameraShakeCheck?.addEventListener("change", (ev) => {
      this.cb.onCameraShake?.(Boolean(ev.target.checked));
    });
    this.reducedMotionCheck?.addEventListener("change", (ev) => {
      this.cb.onReducedMotion?.(Boolean(ev.target.checked));
    });
    this.replayHitBtn?.addEventListener("click", () => {
      this.cb.onReplayHit?.();
    });

    this.sensesMasterCheck?.addEventListener("change", (ev) => {
      this.cb.onSensesChange?.({ master: Boolean(ev.target.checked) });
    });
    for (const [key, el] of Object.entries(this.senseChecks)) {
      el?.addEventListener("change", (ev) => {
        this.cb.onSensesChange?.({ [key]: Boolean(ev.target.checked) });
      });
    }

    this.connModalBtn?.addEventListener("click", () => {
      if (this.modalAction === "take_control") {
        this.cb.onTakeControl();
      } else {
        this.cb.onRetry();
      }
    });
  }

  /**
   * Update sound mute button, volume sliders, and autoplay unlock hint.
   * @param {{ unlocked: boolean, muted: boolean, volume: number, extraSounds?: boolean }} info
   */
  applyAudioState(info) {
    if (!info) return;
    const pct = Math.round(Math.max(0, Math.min(1, info.volume)) * 100);
    for (const btn of [this.audioMuteBtn, this.setAudioMuteBtn]) {
      if (btn) {
        btn.classList.toggle("muted", info.muted);
        btn.classList.toggle("audio-active", !info.muted && info.unlocked);
        btn.classList.toggle("audio-locked", !info.muted && !info.unlocked);
        btn.dataset.audioState = info.muted ? "muted" : info.unlocked ? "on" : "locked";
        btn.textContent = "";
        btn.append(createIconSvg(info.muted ? "sound_off" : "sound_on", "btn-icon"));
        const lbl = document.createElement("span");
        lbl.textContent = info.muted ? "Muted" : info.unlocked ? "Sound" : "Sound";
        btn.append(lbl);
        if (!info.muted) {
          const chip = document.createElement("span");
          chip.className = info.unlocked ? "state-chip state-on" : "state-chip state-warn";
          chip.textContent = info.unlocked ? "ON" : "TAP";
          btn.append(chip);
        }
      }
    }
    for (const sl of [this.audioVolumeSlider, this.setAudioVolumeSlider]) {
      if (sl) {
        if (Number(sl.value) !== pct) {
          sl.value = String(pct);
        }
        sl.disabled = Boolean(info.muted);
        sl.classList.toggle("is-muted", Boolean(info.muted));
      }
    }
    if (this.setAudioValEl) {
      this.setAudioValEl.textContent = info.muted ? "Muted" : `${pct}%`;
    }
    if (this.setAudioMoreCheck) {
      this.setAudioMoreCheck.checked = Boolean(info.extraSounds);
    }
    if (this.audioUnlockHint) {
      this.audioUnlockHint.classList.toggle("hidden", info.unlocked);
    }
  }

  /** @param {boolean} on */
  applyTouchOrbitState(on) {
    this.touchOrbitOn = Boolean(on);
    if (this.setTouchOrbitCheck) {
      this.setTouchOrbitCheck.checked = this.touchOrbitOn;
    }
  }

  _renderSandboxBtn() {
    if (!this.sandboxBtn) return;
    this.sandboxBtn.classList.toggle("active", this.sandboxOn);
    this.sandboxBtn.classList.toggle("switch-on", this.sandboxOn);
    this.sandboxBtn.setAttribute("aria-pressed", this.sandboxOn ? "true" : "false");
    this.sandboxBtn.textContent = "";
    const sLbl = document.createElement("span");
    sLbl.textContent = "Unlock All";
    const track = document.createElement("span");
    track.className = this.sandboxOn ? "switch-track is-on" : "switch-track";
    const knob = document.createElement("span");
    knob.className = "switch-knob";
    track.appendChild(knob);
    this.sandboxBtn.append(sLbl, track);
    if (this.sandboxOn) {
      const chip = document.createElement("span");
      chip.className = "state-chip state-on";
      chip.textContent = "ON";
      this.sandboxBtn.append(chip);
    }
  }

  /** Render the 3-step non-blocking first-play guide (hidden while another tool is active so hints never clash). */
  _renderGuide() {
    if (!this.guideEl || !this.guideTextEl) return;
    const st = this.guide.getState();
    if (!st.visible || this.activeToolId !== 0) {
      if (!this._guideFinishTimer) {
        this.guideEl.classList.add("hidden");
        this.guideEl.classList.remove("guide-complete");
      }
      return;
    }
    this.guideEl.classList.remove("hidden", "guide-complete");
    this.guideEl.dataset.step = st.stepId || "";
    this.guideEl.dataset.stepIndex = String(st.stepIndex);
    this.guideTextEl.textContent = st.text;
    if (this.guideSkipBtn) this.guideSkipBtn.classList.remove("hidden");
  }

  /**
   * Advance the first-play guide on a real player action ("drag" | "flick" | "poke").
   * @param {"drag" | "flick" | "poke"} action
   */
  recordGuideAction(action) {
    const advanced = this.guide.recordAction(action);
    if (!advanced) return false;
    if (this.guide.done && this.guideEl && this.guideTextEl) {
      this.guideEl.classList.remove("hidden");
      this.guideEl.classList.add("guide-complete");
      this.guideTextEl.textContent = "Nice! Try the tools below";
      if (this.guideSkipBtn) this.guideSkipBtn.classList.add("hidden");
      if (this._guideFinishTimer) clearTimeout(this._guideFinishTimer);
      this._guideFinishTimer = setTimeout(() => {
        this._guideFinishTimer = null;
        this.guideEl?.classList.add("hidden");
        this.guideEl?.classList.remove("guide-complete");
      }, 1400);
    } else {
      this._renderGuide();
    }
    return true;
  }

  getGuideState() {
    const st = this.guide.getState();
    const visibleInDom = Boolean(this.guideEl && !this.guideEl.classList.contains("hidden"));
    return { ...st, visibleInDom };
  }

  /**
   * Synchronize Impact Feel controls in the Settings drawer.
   * @param {{ intensity: number, cameraShake: boolean, reducedMotion: boolean, hasReplayClip?: boolean, replayPlaying?: boolean }} info
   */
  applyFeelState(info) {
    if (!info) return;
    const pct = Math.round(Math.max(0, Math.min(1.5, info.intensity)) * 100);
    if (this.feelIntensitySlider && Number(this.feelIntensitySlider.value) !== pct) {
      this.feelIntensitySlider.value = String(pct);
    }
    if (this.feelValEl) {
      this.feelValEl.textContent = pct === 0 ? "Off" : `${pct}%`;
    }
    if (this.cameraShakeCheck) {
      this.cameraShakeCheck.checked = Boolean(info.cameraShake);
    }
    if (this.reducedMotionCheck) {
      this.reducedMotionCheck.checked = Boolean(info.reducedMotion);
    }
    if (this.replayHitBtn) {
      this.replayHitBtn.disabled = !info.hasReplayClip;
      this.replayHitBtn.classList.toggle("active", Boolean(info.replayPlaying));
      this.replayHitBtn.textContent = info.replayPlaying ? "Replaying 0.25\u00d7..." : "Replay Last Hit";
    }
  }

  /**
   * Synchronize Boop Senses master and per-sense checkboxes in the Settings drawer.
   * @param {{ master: boolean, pseudoHaptics: boolean, modalAudio: boolean, vocalTract: boolean, mind: boolean, strainWrinkles: boolean, skinWaves: boolean }} info
   */
  applySensesState(info) {
    if (!info) return;
    if (this.sensesMasterCheck) {
      this.sensesMasterCheck.checked = Boolean(info.master);
    }
    this.sensesSubList?.classList.toggle("disabled", !info.master);
    for (const [key, el] of Object.entries(this.senseChecks)) {
      if (!el) continue;
      el.checked = Boolean(info[key]);
      el.disabled = !info.master;
    }
  }

  /**
   * Update peripheral impact vignette pulse without DOM thrash.
   * @param {number} opacity
   * @param {boolean} isTear
   */
  updateImpactVignette(opacity, isTear) {
    if (!this.impactVignette) return;
    const op = opacity > 0.004 ? Number(opacity.toFixed(3)) : 0;
    if (op === this._lastVignetteOpacity && isTear === this._lastVignetteTear) return;
    this._lastVignetteOpacity = op;
    this._lastVignetteTear = isTear;
    this.impactVignette.style.opacity = String(op);
    this.impactVignette.classList.toggle("tear", Boolean(isTear));
  }

  /** @param {boolean} visible */
  setUiVisible(visible) {
    if (this.uiRoot) {
      this.uiRoot.classList.toggle("hidden", !visible);
    }
  }

  /** @param {boolean} open */
  setSettingsVisible(open) {
    this.settingsOpen = Boolean(open);
    if (this.settingsOpen) this.hideToast();
    this.settingsPanel?.classList.toggle("hidden", !this.settingsOpen);
    this.settingsBtn?.classList.toggle("active", this.settingsOpen);
  }

  /** @param {boolean} open */
  setHelpVisible(open) {
    this.helpOpen = Boolean(open);
    this.helpOverlay?.classList.toggle("hidden", !this.helpOpen);
    this.helpBtn?.classList.toggle("active", this.helpOpen);
  }

  /** @param {boolean} on */
  setDebugVisible(on) {
    this.debugOn = Boolean(on);
    this.debugPanel?.classList.toggle("hidden", !this.debugOn);
    this.debugBtn?.classList.toggle("active", this.debugOn);
    if (this.setDebugCheck) this.setDebugCheck.checked = this.debugOn;
    this.cb.onToggleDebug(this.debugOn);
  }

  /** @param {any} hello */
  applyHello(hello) {
    this.tools = Array.isArray(hello.tools) ? hello.tools : [];
    this.presets = Array.isArray(hello.presets) ? hello.presets : [];
    if (typeof hello.default_preset === "number") {
      this.activePresetId = hello.default_preset;
    }
    this._renderTools();
    this._renderPresets();
    this._updateToolHint();
  }

  /** @param {any} scene */
  applyScene(scene) {
    if (Array.isArray(scene.unlocked_tools)) {
      this.unlockedSet = new Set(scene.unlocked_tools);
    }
    if (Array.isArray(scene.bodies)) {
      this.secondBodyOn = scene.bodies.length > 1;
    }
    if (scene.settings) {
      if (typeof scene.settings.preset === "number") {
        this.activePresetId = scene.settings.preset;
      }
      if (typeof scene.settings.toughness === "number") {
        this.toughness = scene.settings.toughness;
        if (this.toughnessSlider) {
          this.toughnessSlider.value = String(this.toughness);
        }
        if (this.toughnessValEl) {
          this.toughnessValEl.textContent = `${this.toughness.toFixed(2)}\u00d7`;
        }
      }
      if (typeof scene.settings.reflexes === "boolean") {
        this.reflexesOn = scene.settings.reflexes;
        if (this.setReflexesCheck) this.setReflexesCheck.checked = this.reflexesOn;
      }
      if (typeof scene.settings.sandbox === "boolean") {
        this.sandboxOn = scene.settings.sandbox;
        this._renderSandboxBtn();
        if (typeof document !== "undefined" && document.body) {
          document.body.classList.toggle("free-play-on", this.sandboxOn);
        }
        if (this.setSandboxCheck) this.setSandboxCheck.checked = this.sandboxOn;
      }
      if (typeof scene.settings.gravity_mode === "string") {
        this.gravityMode = scene.settings.gravity_mode;
      }
      if (typeof scene.settings.time_scale === "number") {
        this.timeScale = scene.settings.time_scale;
      }
    }
    this._updateWorldStateIndicators();
    this._renderTools();
    this._renderPresets();
  }

  /**
   * Synchronize world state pills from live SNAPSHOT gravity & time_scale as well.
   * @param {number[] | null} gravity
   * @param {number} timeScale
   */
  updateFromSnapshotWorld(gravity, timeScale, markers = null) {
    if (this.clearPinsBtn && Array.isArray(markers)) {
      const hasPin = markers.some((m) => m && (m.kind === 0 || m.kind === 2));
      this.clearPinsBtn.classList.toggle("hidden", !hasPin);
    }
    let gMode = this.gravityMode;
    if (gravity && gravity.length >= 3) {
      const mag = Math.hypot(gravity[0], gravity[1], gravity[2]);
      if (mag < 1.5) gMode = "zero";
      else if (gravity[1] > 1.5) gMode = "flip";
      else gMode = "normal";
    }
    const ts = Number.isFinite(timeScale) ? timeScale : this.timeScale;
    if (gMode !== this.gravityMode || Math.abs(ts - this.timeScale) > 0.02) {
      this.gravityMode = gMode;
      this.timeScale = ts;
      this._updateWorldStateIndicators();
      this._renderTools();
    }
  }

  _updateWorldStateIndicators() {
    const showGrav = this.gravityMode === "flip" || this.gravityMode === "zero";
    const showSlow = this.timeScale < 0.92;
    const showSecond = Boolean(this.secondBodyOn);
    const showSandbox = Boolean(this.sandboxOn);

    if (this.badgeGravity) {
      this.badgeGravity.classList.toggle("hidden", !showGrav);
      this.badgeGravity.classList.toggle("pill-grav-flip", this.gravityMode === "flip");
      this.badgeGravity.classList.toggle("pill-grav-zero", this.gravityMode === "zero");
      if (this.gravityMode === "flip") {
        this.badgeGravity.textContent = "\u2191 Gravity Flipped \u00d7";
      } else if (this.gravityMode === "zero") {
        this.badgeGravity.textContent = "\u25ce No Gravity \u00d7";
      }
    }
    if (this.badgeSlowMo) {
      this.badgeSlowMo.classList.toggle("hidden", !showSlow);
      if (showSlow) {
        this.badgeSlowMo.textContent = `Slow-Mo ${this.timeScale.toFixed(2)}\u00d7 \u00d7`;
      }
    }
    if (this.badgeSecondBody) {
      this.badgeSecondBody.classList.toggle("hidden", !showSecond);
      if (showSecond) {
        this.badgeSecondBody.textContent = "2 Boops \u00d7";
      }
    }
    if (this.badgeSandbox) {
      this.badgeSandbox.classList.toggle("hidden", !showSandbox);
      if (showSandbox) {
        this.badgeSandbox.textContent = "Unlock All ON \u00d7";
      }
    }
    if (this.worldStateBar) {
      this.worldStateBar.classList.toggle("hidden", !showGrav && !showSlow && !showSecond && !showSandbox);
    }
    if (this.slowMoVignette) {
      this.slowMoVignette.classList.toggle("hidden", !showSlow);
    }
  }

  /** @param {number} toolId */
  setActiveTool(toolId) {
    this.activeToolId = toolId;
    this._renderTools(true);
    this._renderGuide();
    this._updateToolHint();
  }

  /**
   * Temporarily display a status/locked/toggle hint in `#tool-hint-pill`,
   * then automatically restore the active pointer tool's hint.
   * @param {string} text
   * @param {number} [durationMs=3400]
   */
  showToolHintText(text, durationMs = 3400) {
    if (!this.toolHintPill || !text) return;
    if (this._tempHintTimer) clearTimeout(this._tempHintTimer);
    this.toolHintPill.textContent = text;
    this.toolHintPill.classList.remove("hidden");
    this._tempHintTimer = setTimeout(() => {
      this._tempHintTimer = null;
      this._updateToolHint();
    }, durationMs);
  }

  _updateToolHint() {
    if (!this.toolHintPill) return;
    if (this._tempHintTimer) {
      clearTimeout(this._tempHintTimer);
      this._tempHintTimer = null;
    }
    const over = this.toolHintOverride ? this.toolHintOverride() : null;
    const hint = over || getToolHint(this.activeToolId, { coarse: this._isCoarsePointer });
    if (hint) {
      this.toolHintPill.textContent = hint;
      this.toolHintPill.classList.remove("hidden");
    } else {
      this.toolHintPill.classList.add("hidden");
    }
  }

  /**
   * Handle keyboard shortcut selecting a pointer tool or firing a command toy.
   * @param {number} toolId
   */
  activateToolById(toolId) {
    const tool = this.tools.find((t) => t.id === toolId);
    if (!tool) return;
    const unlocked = this.sandboxOn || this.unlockedSet.has(tool.id);
    if (tool.kind === "pointer") {
      if (!unlocked) {
        const label = TOOL_LABELS[tool.name] || tool.name;
        this.showToast(`Locked: ${label} — keep playing or enable Sandbox`, "error");
        return;
      }
      this.activeToolId = tool.id;
      this.cb.onSelectTool(tool);
      this._renderTools();
      this._updateToolHint();
    } else {
      this._runCommandTool(tool);
    }
  }

  /**
   * Highlight a newly unlocked tool and display a celebratory toast (EVENT_TYPE.UNLOCK).
   * @param {number} toolId
   */
  notifyUnlock(toolId) {
    const tool = this.tools.find((t) => t.id === toolId);
    const label = tool ? TOOL_LABELS[tool.name] || tool.name : `Toy #${toolId}`;
    const tierSuffix = tool ? ` (Tier ${tool.tier})` : "";
    this.unlockedSet.add(toolId);
    const expireAt = performance.now() + 3600;
    this.recentUnlocks.set(toolId, expireAt);
    this._renderTools();
    this.showToast(`Unlocked: ${label}${tierSuffix}`, "unlock");
    setTimeout(() => {
      if ((this.recentUnlocks.get(toolId) || 0) <= performance.now() + 50) {
        this.recentUnlocks.delete(toolId);
        this._renderTools();
      }
    }, 3700);
  }

  /**
   * Display a brief human-readable error for a failed REPLY (`locked`, `range`, `busy`).
   * @param {string} errorCode
   */
  showReplyError(errorCode) {
    const text = REPLY_ERROR_TEXT[errorCode] || `Action unavailable: ${errorCode}`;
    this.showToast(text, "error");
  }

  _isCommandToolActive(tool) {
    if (tool.name === "gravity_flip") return this.gravityMode === "flip";
    if (tool.name === "zero_g") return this.gravityMode === "zero";
    if (tool.name === "slow_motion") return this.timeScale < 0.92;
    if (tool.name === "second_body") return this.secondBodyOn;
    return false;
  }

  _renderTools(ensureActiveVisible = false) {
    if (!this.toolBar) return;
    if (this.toolBarOverride && this.toolBarOverride(this.toolBar)) {
      this._updateToolScrollCues();
      return;
    }
    const prevScrollLeft = this.toolBar.scrollLeft;
    this.toolBar.innerHTML = "";
    const now = performance.now();

    // Separate pointer tools (1 active in hand, solid blue) from world switches
    // (independent ON/OFF toggle pills with sliding switch knob) so two things never look ambiguously "on".
    const pointerTools = [];
    const switchTools = [];
    for (const tool of this.tools) {
      if (isToolMergedOutOfPalette(tool.name, this.activeToolId)) {
        continue;
      }
      if (tool.kind === "pointer") {
        pointerTools.push(tool);
      } else {
        switchTools.push(tool);
      }
    }

    const groups = [
      { key: "tools", tagText: "TOOLS", list: pointerTools, isSwitchGroup: false },
      { key: "switches", tagText: "SWITCHES", list: switchTools, isSwitchGroup: true },
    ];

    for (const g of groups) {
      if (!g.list.length) continue;

      const group = document.createElement("div");
      group.className = g.isSwitchGroup ? "tier-group group-switches" : "tier-group group-tools";
      group.dataset.group = g.key;

      const tag = document.createElement("span");
      tag.className = "tier-tag";
      tag.textContent = g.tagText;
      group.appendChild(tag);

      for (const tool of g.list) {
        const tier = tool.tier ?? 1;
        const unlocked = this.sandboxOn || this.unlockedSet.has(tool.id);
        const isCmd = tool.kind !== "pointer";
        const isCmdOn = isCmd && this._isCommandToolActive(tool);
        const meta = getControlMeta(tool.name);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "tool-btn";
        if (isCmd) btn.classList.add("cmd-tool");
        if (!unlocked) btn.classList.add("locked");
        btn.dataset.toolId = String(tool.id);
        btn.dataset.toolName = tool.name;
        btn.dataset.tier = String(tier);
        btn.dataset.locked = unlocked ? "0" : "1";
        btn.dataset.active = unlocked && ((!isCmd && tool.id === this.activeToolId) || isCmdOn) ? "1" : "0";
        btn.setAttribute("aria-pressed", btn.dataset.active === "1" ? "true" : "false");

        if (unlocked) {
          if (!isCmd && tool.id === this.activeToolId) {
            btn.classList.add("active");
          } else if (isCmdOn) {
            btn.classList.add("switch-on");
          }
        }
        if ((this.recentUnlocks.get(tool.id) || 0) > now) {
          btn.classList.add("just-unlocked");
        }

        const label = getToolLabel(tool.name);
        const shortcut = TOOL_SHORTCUTS[tool.name];
        const hintDesc = getToolHint(tool.name, { coarse: this._isCoarsePointer, isOn: isCmdOn });
        btn.title = unlocked
          ? `${label}${shortcut ? ` (${shortcut})` : ""}: ${hintDesc}`
          : `${label} — Locked; ${meta?.lockedSummary || "buy in Shop or turn on Free Play"}`;

        if (!unlocked) {
          btn.appendChild(createIconSvg("lock", "lock-icon"));
        }
        btn.appendChild(createIconSvg(meta?.icon || "hand", "tool-icon"));

        const txt = document.createElement("span");
        txt.className = "tool-lbl";
        txt.textContent = label;
        btn.appendChild(txt);

        if (isCmd && unlocked && tool.name !== "heal") {
          const track = document.createElement("span");
          track.className = isCmdOn ? "switch-track is-on" : "switch-track";
          const knob = document.createElement("span");
          knob.className = "switch-knob";
          track.appendChild(knob);
          btn.appendChild(track);
        }

        if (isCmdOn && unlocked) {
          const onChip = document.createElement("span");
          onChip.className = "on-chip";
          onChip.textContent = "ON";
          btn.appendChild(onChip);
        }

        btn.addEventListener("click", () => {
          if (!unlocked) {
            const lockedMsg = getLockedToolHint(tool.name, { coarse: this._isCoarsePointer });
            this.showToolHintText(lockedMsg, 3200);
            if (isCmd) {
              // Let server enforce and return REPLY error: "locked"
              this._runCommandTool(tool);
            } else {
              this.showToast(lockedMsg, "error");
            }
            return;
          }
          if (!isCmd) {
            this.activeToolId = tool.id;
            this.cb.onSelectTool(tool);
            this._renderTools();
            this._updateToolHint();
          } else {
            this._runCommandTool(tool);
          }
        });

        group.appendChild(btn);
      }

      if (group.querySelector(".tool-btn")) {
        this.toolBar.appendChild(group);
      }
    }
    this.onToolBarRendered?.(this.toolBar);
    this.toolBar.scrollLeft = prevScrollLeft;
    if (ensureActiveVisible) {
      const activeBtn = this.toolBar.querySelector(`.tool-btn[data-tool-id="${this.activeToolId}"]`);
      if (activeBtn) {
        const barLeft = this.toolBar.scrollLeft;
        const barW = this.toolBar.clientWidth;
        const btnLeft = activeBtn.offsetLeft;
        const btnRight = btnLeft + activeBtn.offsetWidth;
        if (btnLeft < barLeft + 8) {
          this.toolBar.scrollLeft = Math.max(0, btnLeft - 12);
        } else if (btnRight > barLeft + barW - 8) {
          this.toolBar.scrollLeft = Math.max(0, btnRight - barW + 14);
        }
      }
    }
    this._updateToolScrollCues();
  }

  _runCommandTool(tool) {
    if (tool.name === "gravity_flip") {
      const next = this.gravityMode === "flip" ? "normal" : "flip";
      this.cb.onCommand({ cmd: "set_gravity", mode: next });
      this.showToolHintText(getToolHint(tool.name, { coarse: this._isCoarsePointer, isOn: next === "flip" }), 3400);
    } else if (tool.name === "zero_g") {
      const next = this.gravityMode === "zero" ? "normal" : "zero";
      this.cb.onCommand({ cmd: "set_gravity", mode: next });
      this.showToolHintText(getToolHint(tool.name, { coarse: this._isCoarsePointer, isOn: next === "zero" }), 3400);
    } else if (tool.name === "slow_motion") {
      const next = this.timeScale < 0.92 ? 1.0 : 0.25;
      this.cb.onCommand({ cmd: "set_time_scale", value: next });
      this.showToolHintText(getToolHint(tool.name, { coarse: this._isCoarsePointer, isOn: next < 0.92 }), 3400);
    } else if (tool.name === "heal") {
      this.cb.onCommand({ cmd: "heal" });
      this.showToolHintText(getToolHint(tool.name, { coarse: this._isCoarsePointer, isOn: true }), 2600);
    } else if (tool.name === "second_body") {
      const nextOn = !this.secondBodyOn;
      this.cb.onCommand({ cmd: "second_body", on: nextOn });
      this.showToolHintText(getToolHint(tool.name, { coarse: this._isCoarsePointer, isOn: nextOn }), 3400);
    }
  }

  _renderPresets() {
    const targets = [this.presetBar, this.settingsPresetBar].filter(Boolean);
    for (const container of targets) {
      container.innerHTML = "";
      const isSettingsBar = container === this.settingsPresetBar;
      for (const p of this.presets) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "preset-btn";
        if (!isSettingsBar) {
          btn.dataset.presetId = String(p.id);
        } else {
          btn.dataset.settingsPresetId = String(p.id);
        }
        if (p.id === this.activePresetId) btn.classList.add("active");

        const dot = document.createElement("span");
        dot.className = "swatch";
        dot.style.backgroundColor = PRESET_SWATCH[p.id] || "#94a3b8";
        btn.appendChild(dot);

        const span = document.createElement("span");
        span.textContent = p.name;
        btn.appendChild(span);

        btn.addEventListener("click", () => {
          this.activePresetId = p.id;
          this.cb.onSelectPreset(p.id);
          this._renderPresets();
        });
        container.appendChild(btn);
      }
    }
  }

  /** @param {any} status */
  applyStatus(status) {
    if (!status) return;
    const phase = status.phase;
    if (phase === "loading") {
      const pct = Math.max(0, Math.min(100, Math.round((status.progress || 0) * 100)));
      this.loadingOverlay?.classList.remove("hidden");
      this.busyBanner?.classList.add("hidden");
      if (this.loadingFill) this.loadingFill.style.width = `${pct}%`;
      if (this.loadingPct) this.loadingPct.textContent = `${pct}%`;
      if (this.loadingDetail) {
        this.loadingDetail.textContent = status.detail || "Starting physics engine...";
      }
    } else if (phase === "busy") {
      this.loadingOverlay?.classList.add("hidden");
      this.busyBanner?.classList.remove("hidden");
      if (this.busyText) {
        const ms = status.expected_ms ? ` (~${status.expected_ms} ms)` : "";
        this.busyText.textContent = `${status.detail || "Updating solver..."}${ms}`;
      }
    } else if (phase === "ready") {
      this.loadingOverlay?.classList.add("hidden");
      this.busyBanner?.classList.add("hidden");
    }

    if (status.notice) {
      this.showToast(status.notice);
    }
  }

  /**
   * Update connection status badge & modal (§1.6).
   * @param {string} connState
   * @param {string} detail
   */
  applyConnectionState(connState, detail) {
    if (this.connBadge) {
      this.connBadge.dataset.state = connState;
      const labels = {
        connecting: "Connecting",
        loading: "Loading",
        ready: "Ready",
        busy: "Busy",
        replaced: "Replaced",
        error: "Error",
        disconnected: "Offline",
        not_responding: "Not Responding",
      };
      this.connBadge.textContent = labels[connState] || connState;
    }

    if (connState === "ready") {
      this.connModal?.classList.add("hidden");
      this.loadingOverlay?.classList.add("hidden");
      this.busyBanner?.classList.add("hidden");
      return;
    }

    if (connState === "loading" || connState === "connecting") {
      this.connModal?.classList.add("hidden");
      this.loadingOverlay?.classList.remove("hidden");
      if (this.loadingDetail && detail) this.loadingDetail.textContent = detail;
      return;
    }

    if (connState === "busy") {
      this.connModal?.classList.add("hidden");
      this.busyBanner?.classList.remove("hidden");
      if (this.busyText && detail) this.busyText.textContent = detail;
      return;
    }

    this.loadingOverlay?.classList.add("hidden");
    this.busyBanner?.classList.add("hidden");
    this.connModal?.classList.remove("hidden");

    if (connState === "replaced") {
      this.modalAction = "take_control";
      if (this.connModalTitle) this.connModalTitle.textContent = "Open in another tab";
      if (this.connModalBody) {
        this.connModalBody.textContent =
          "Another browser tab took control of Squishy Studio. Click below to take control back.";
      }
      if (this.connModalBtn) {
        this.connModalBtn.textContent = "Take Control";
        this.connModalBtn.classList.remove("hidden");
      }
    } else if (connState === "error") {
      this.modalAction = "retry";
      if (this.connModalTitle) this.connModalTitle.textContent = "Connection Error";
      if (this.connModalBody) this.connModalBody.textContent = detail || "Protocol error.";
      if (this.connModalBtn) {
        this.connModalBtn.textContent = "Reload Page";
        this.connModalBtn.classList.remove("hidden");
      }
    } else if (connState === "not_responding") {
      this.modalAction = "retry";
      if (this.connModalTitle) this.connModalTitle.textContent = "Server not responding";
      if (this.connModalBody) {
        this.connModalBody.textContent =
          "No simulation frames received for over 2 seconds. Waiting for the server...";
      }
      if (this.connModalBtn) {
        this.connModalBtn.textContent = "Reconnect Now";
        this.connModalBtn.classList.remove("hidden");
      }
    } else {
      this.modalAction = "retry";
      if (this.connModalTitle) this.connModalTitle.textContent = "Connection lost";
      if (this.connModalBody) {
        this.connModalBody.textContent =
          detail || "Lost connection to the local server. Retrying every second...";
      }
      if (this.connModalBtn) {
        this.connModalBtn.textContent = "Retry Now";
        this.connModalBtn.classList.remove("hidden");
      }
    }
  }

  /**
   * @param {string} text
   * @param {"info" | "unlock" | "error"} [kind="info"]
   */
  hideToast() {
    if (this.toastTimer) {
      clearTimeout(this.toastTimer);
      this.toastTimer = null;
    }
    this.toastEl?.classList.add("hidden");
  }

  showToast(text, kind = "info") {
    if (!this.toastEl) return;
    this.toastEl.textContent = text;
    this.toastEl.classList.remove("hidden", "toast-unlock", "toast-error");
    if (kind === "unlock") this.toastEl.classList.add("toast-unlock");
    else if (kind === "error") this.toastEl.classList.add("toast-error");
    if (this.toastTimer) clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => {
      this.toastEl?.classList.add("hidden");
    }, kind === "unlock" ? 3200 : 2600);
  }

  /**
   * Update the Debug HUD text (called from rAF when debugOn).
   * @param {import("./state.js").ClientState} state
   * @param {import("./scene.js").StudioScene} scene
   */
  updateDebugHud(state, scene) {
    if (!this.debugOn || !this.debugPre) return;
    const t = state.getTimingSummary();
    const st = state.stats;
    const vfx = scene.vfx?.getStats();
    const rs = scene.getRenderStats ? scene.getRenderStats() : null;
    const lines = [
      `Frame: ${state.drawnFrame}  Epoch: ${state.topoEpoch}`,
      `Mesh: ${state.nVerts} verts, ${state.nTris} tris (${(scene.surfaceBuffers?.interiorIndexCount || 0) / 3} interior)`,
      `Client: ${t.fps.toFixed(1)} FPS | p50 ${t.frameMsP50.toFixed(1)} ms | p95 ${t.frameMsP95.toFixed(1)} ms | draws=${rs?.drawCalls ?? "-"}`,
      `Latency: p50 ${t.latencyMsP50.toFixed(1)} ms | p95 ${t.latencyMsP95.toFixed(1)} ms (n=${t.latencySamples})`,
      `VFX: particles=${vfx?.activeParticles ?? 0} (pk ${vfx?.peakActiveParticles ?? 0}) | decals=${vfx?.activeDecals ?? 0} | rings=${vfx?.activeShockwaves ?? 0} | scale=${this.timeScale.toFixed(2)}x`,
    ];
    if (st) {
      lines.push(
        `Server: p50 ${(st.frame_ms_p50 ?? 0).toFixed(2)} ms | p99 ${(st.frame_ms_p99 ?? 0).toFixed(2)} ms | K=${st.k_iters ?? "-"}`,
        `Health: I_self=${st.i_self ?? 0} | pieces=${st.n_pieces ?? 1} | hitches=${st.hitches ?? 0} | rollbacks=${st.rollbacks ?? 0}`,
        `Contact: pairs=${st.contact_pairs ?? 0} | DAT=${st.dat_refreshes ?? 0} | grace=${st.grace_pairs ?? 0} | ovf=${st.overflows ?? 0}`,
        `Mem: GPU ${(st.gpu_mem_mb ?? 0).toFixed(0)} MB | RSS ${(st.host_rss_mb ?? 0).toFixed(0)} MB`
      );
    }
    this.debugPre.textContent = lines.join("\n");
  }
}
