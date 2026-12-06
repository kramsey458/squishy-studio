/**
 * Minimal, legible HUD, loading/connection overlays, tool palette, presets,
 * and debug HUD (§1.6, §2.1, §2.6, §2.7, §2.8).
 */

const TOOL_LABELS = {
  grab: "Grab",
  poke: "Poke",
  pin: "Pin",
  ball: "Ball",
  crate: "Crate",
  bowling_ball: "Bowling",
  bat: "Bat",
  gravity_flip: "Flip G",
  zero_g: "Zero-G",
  slow_motion: "Slow-Mo",
  fan: "Fan",
  vortex: "Vortex",
  freeze_ray: "Freeze",
  soften_ray: "Soften",
  sticky: "Sticky",
  blade: "Blade",
  shockwave: "Pulse",
  heal: "Heal",
  second_body: "2nd Boop",
};

const PRESET_SWATCH = {
  0: "#38d9a9",
  1: "#ff7f5c",
  2: "#4f86f7",
  3: "#f0be67",
};

export class HudController {
  /**
   * @param {{
   *   onSelectTool: (tool: any) => void,
   *   onSelectPreset: (presetId: number) => void,
   *   onCommand: (payload: Record<string, unknown>) => void,
   *   onToggleDebug: (on: boolean) => void,
   *   onTakeControl: () => void,
   *   onRetry: () => void,
   * }} callbacks
   */
  constructor(callbacks) {
    this.cb = callbacks;
    this.uiRoot = document.getElementById("hud-root");
    this.toolBar = document.getElementById("tool-bar");
    this.presetBar = document.getElementById("preset-bar");
    this.connBadge = document.getElementById("conn-badge");
    this.debugPanel = document.getElementById("debug-panel");
    this.debugPre = document.getElementById("debug-pre");
    this.debugBtn = document.getElementById("btn-debug");
    this.sandboxBtn = document.getElementById("btn-sandbox");
    this.resetBtn = document.getElementById("btn-reset");
    this.clearPinsBtn = document.getElementById("btn-clear-pins");
    this.audioMuteBtn = document.getElementById("btn-audio-mute");
    this.audioVolumeSlider = document.getElementById("audio-volume");
    this.audioUnlockHint = document.getElementById("audio-unlock-hint");
    this.toastEl = document.getElementById("notice-toast");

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
    this.unlockedSet = new Set([0, 2]);
    this.activeToolId = 0;
    this.activePresetId = 1;
    this.sandboxOn = false;
    this.debugOn = false;
    this.gravityMode = "normal";
    this.timeScale = 1.0;
    this.toastTimer = null;
    this.modalAction = "retry";

    this._bindButtons();
  }

  _bindButtons() {
    this.resetBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "reset" });
    });
    this.clearPinsBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "clear_pins" });
    });
    this.sandboxBtn?.addEventListener("click", () => {
      this.cb.onCommand({ cmd: "set_sandbox", on: !this.sandboxOn });
    });
    this.debugBtn?.addEventListener("click", () => {
      this.setDebugVisible(!this.debugOn);
    });
    this.audioMuteBtn?.addEventListener("click", () => {
      this.cb.onAudioUnlock?.();
      this.cb.onAudioToggleMute?.();
    });
    this.audioVolumeSlider?.addEventListener("input", (ev) => {
      this.cb.onAudioUnlock?.();
      const val = Number(ev.target.value) / 100;
      this.cb.onAudioVolume?.(val);
    });
    this.audioUnlockHint?.addEventListener("click", () => {
      this.cb.onAudioUnlock?.();
    });
    this.connModalBtn?.addEventListener("click", () => {
      if (this.modalAction === "take_control") {
        this.cb.onTakeControl();
      } else {
        this.cb.onRetry();
      }
    });
  }

  /**
   * Update sound mute button, volume slider, and autoplay unlock hint.
   * @param {{ unlocked: boolean, muted: boolean, volume: number }} info
   */
  applyAudioState(info) {
    if (!info) return;
    if (this.audioMuteBtn) {
      this.audioMuteBtn.classList.toggle("muted", info.muted);
      this.audioMuteBtn.textContent = info.muted ? "Muted" : "Sound";
    }
    if (this.audioVolumeSlider) {
      const pct = Math.round(Math.max(0, Math.min(1, info.volume)) * 100);
      if (Number(this.audioVolumeSlider.value) !== pct) {
        this.audioVolumeSlider.value = String(pct);
      }
    }
    if (this.audioUnlockHint) {
      this.audioUnlockHint.classList.toggle("hidden", info.unlocked);
    }
  }

  /** @param {boolean} visible */
  setUiVisible(visible) {
    if (this.uiRoot) {
      this.uiRoot.classList.toggle("hidden", !visible);
    }
  }

  /** @param {boolean} on */
  setDebugVisible(on) {
    this.debugOn = on;
    this.debugPanel?.classList.toggle("hidden", !on);
    this.debugBtn?.classList.toggle("active", on);
    this.cb.onToggleDebug(on);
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
  }

  /** @param {any} scene */
  applyScene(scene) {
    if (Array.isArray(scene.unlocked_tools)) {
      this.unlockedSet = new Set(scene.unlocked_tools);
    }
    if (scene.settings) {
      if (typeof scene.settings.preset === "number") {
        this.activePresetId = scene.settings.preset;
      }
      if (typeof scene.settings.sandbox === "boolean") {
        this.sandboxOn = scene.settings.sandbox;
        this.sandboxBtn?.classList.toggle("active", this.sandboxOn);
      }
      if (typeof scene.settings.gravity_mode === "string") {
        this.gravityMode = scene.settings.gravity_mode;
      }
      if (typeof scene.settings.time_scale === "number") {
        this.timeScale = scene.settings.time_scale;
      }
    }
    this._renderTools();
    this._renderPresets();
  }

  /** @param {number} toolId */
  setActiveTool(toolId) {
    this.activeToolId = toolId;
    this._renderTools();
  }

  _renderTools() {
    if (!this.toolBar) return;
    this.toolBar.innerHTML = "";
    let lockedCount = 0;
    for (const tool of this.tools) {
      const unlocked = this.sandboxOn || this.unlockedSet.has(tool.id);
      if (!unlocked) {
        lockedCount++;
        continue;
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tool-btn";
      btn.dataset.toolId = String(tool.id);
      btn.dataset.toolName = tool.name;
      if (tool.kind === "pointer" && tool.id === this.activeToolId) {
        btn.classList.add("active");
      }
      const label = TOOL_LABELS[tool.name] || tool.name;
      btn.title = `${label} (Tier ${tool.tier})`;
      btn.textContent = label;
      btn.addEventListener("click", () => {
        if (tool.kind === "pointer") {
          this.activeToolId = tool.id;
          this.cb.onSelectTool(tool);
          this._renderTools();
        } else {
          this._runCommandTool(tool);
        }
      });
      this.toolBar.appendChild(btn);
    }
    if (lockedCount > 0) {
      const badge = document.createElement("button");
      badge.type = "button";
      badge.className = "tool-btn locked";
      badge.title = "Enable Sandbox to unlock all toys";
      badge.textContent = `+${lockedCount} locked`;
      badge.addEventListener("click", () => {
        this.cb.onCommand({ cmd: "set_sandbox", on: true });
      });
      this.toolBar.appendChild(badge);
    }
  }

  _runCommandTool(tool) {
    if (tool.name === "gravity_flip") {
      const next = this.gravityMode === "flip" ? "normal" : "flip";
      this.cb.onCommand({ cmd: "set_gravity", mode: next });
    } else if (tool.name === "zero_g") {
      const next = this.gravityMode === "zero" ? "normal" : "zero";
      this.cb.onCommand({ cmd: "set_gravity", mode: next });
    } else if (tool.name === "slow_motion") {
      const next = this.timeScale < 0.9 ? 1.0 : 0.25;
      this.cb.onCommand({ cmd: "set_time_scale", value: next });
    } else if (tool.name === "heal") {
      this.cb.onCommand({ cmd: "heal" });
    } else if (tool.name === "second_body") {
      this.cb.onCommand({ cmd: "second_body", on: true });
    }
  }

  _renderPresets() {
    if (!this.presetBar) return;
    this.presetBar.innerHTML = "";
    for (const p of this.presets) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "preset-btn";
      btn.dataset.presetId = String(p.id);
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
      this.presetBar.appendChild(btn);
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
        ready: "Live",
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

    // Modal states: replaced (4001), error (4002/4004), disconnected, not_responding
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

  /** @param {string} text */
  showToast(text) {
    if (!this.toastEl) return;
    this.toastEl.textContent = text;
    this.toastEl.classList.remove("hidden");
    if (this.toastTimer) clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => {
      this.toastEl?.classList.add("hidden");
    }, 2800);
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
    const lines = [
      `Frame: ${state.drawnFrame}  Epoch: ${state.topoEpoch}`,
      `Mesh: ${state.nVerts} verts, ${state.nTris} tris (${(scene.surfaceBuffers?.interiorIndexCount || 0) / 3} interior)`,
      `Client: ${t.fps.toFixed(1)} FPS | p50 ${t.frameMsP50.toFixed(1)} ms | p95 ${t.frameMsP95.toFixed(1)} ms`,
      `Latency: p50 ${t.latencyMsP50.toFixed(1)} ms | p95 ${t.latencyMsP95.toFixed(1)} ms (n=${t.latencySamples})`,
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
