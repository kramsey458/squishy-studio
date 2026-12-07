/**
 * Squishy Studio browser entry point.
 *
 * URL parameters (documented in tests/e2e/README.md):
 *   ?cam=default|front|three_quarter|side|top|closeup|tear
 *   ?ui=0|1
 *   ?debug=0|1
 *   ?ws=ws://127.0.0.1:<port>/ws
 */

import { AudioManager, runOfflineAudioRenderTest } from "./audio.js";
import { ConnectionManager } from "./connection.js";
import { HudController } from "./hud.js";
import { InputController } from "./input.js";
import { EVENT_TYPE } from "./protocol.js";
import { StudioScene } from "./scene.js";
import { ClientState } from "./state.js";

// Capture console errors & uncaught exceptions for window.__squishy
const consoleErrors = [];
const origConsoleError = console.error.bind(console);
console.error = (...args) => {
  consoleErrors.push({
    source: "console.error",
    message: args.map((a) => (a instanceof Error ? a.message : String(a))).join(" "),
    timeMs: performance.now(),
  });
  origConsoleError(...args);
};
window.addEventListener("error", (ev) => {
  consoleErrors.push({
    source: "window.error",
    message: ev.message || String(ev.error || "Unknown error"),
    timeMs: performance.now(),
  });
});
window.addEventListener("unhandledrejection", (ev) => {
  consoleErrors.push({
    source: "unhandledrejection",
    message: ev.reason instanceof Error ? ev.reason.message : String(ev.reason),
    timeMs: performance.now(),
  });
});

const params = new URLSearchParams(window.location.search);
const camParam = params.get("cam") || "default";
const uiParam = params.get("ui");
const debugParam = params.get("debug");
const wsParam = params.get("ws");
const feelParam = params.get("feel");

const defaultWsUrl = `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws`;
const wsUrl = wsParam || defaultWsUrl;

const canvas = document.getElementById("viewport");
const state = new ClientState();
const studioScene = new StudioScene(canvas);
studioScene.setCameraPreset(camParam);
if (feelParam === "0" || feelParam === "false") {
  studioScene.setFeelSettings({ intensity: 0.0 }, false);
} else if (feelParam === "1" || feelParam === "true") {
  studioScene.setFeelSettings({ intensity: 1.0, cameraShake: true }, false);
}

let connection;
let inputCtrl;
let hud;

const audio = new AudioManager({
  onStateChange(info) {
    hud?.applyAudioState(info);
  },
});

hud = new HudController({
  onSelectTool(tool) {
    audio.unlockFromGesture();
    inputCtrl.setTool(tool.id);
  },
  onSelectPreset(presetId) {
    audio.unlockFromGesture();
    connection.sendCommand({ cmd: "set_preset", preset: presetId }).catch(() => {});
  },
  onCommand(payload) {
    audio.unlockFromGesture();
    connection.sendCommand(payload).catch(() => {});
  },
  onToggleDebug(on) {
    if (connection?.ws && connection.ws.readyState === WebSocket.OPEN) {
      connection.sendCommand({ cmd: "set_debug", on }).catch(() => {});
    }
  },
  onAudioToggleMute() {
    audio.toggleMute();
  },
  onAudioVolume(vol) {
    audio.setVolume(vol);
  },
  onAudioUnlock() {
    audio.unlockFromGesture();
  },
  onFeelIntensity(val) {
    studioScene.setFeelSettings({ intensity: val });
  },
  onCameraShake(on) {
    studioScene.setFeelSettings({ cameraShake: on });
  },
  onReducedMotion(on) {
    studioScene.setFeelSettings({ reducedMotion: on });
  },
  onReplayHit() {
    studioScene.triggerImpactReplay(state);
  },
  onTakeControl() {
    audio.unlockFromGesture();
    connection.takeControl();
  },
  onRetry() {
    audio.unlockFromGesture();
    if (connection.connectionState === "error") {
      window.location.reload();
    } else {
      connection.takeControl();
    }
  },
});

hud.applyAudioState({
  unlocked: audio.unlocked,
  muted: audio.muted,
  volume: audio.volume,
});

studioScene.onFeelChange = (info) => {
  hud.applyFeelState(info);
  audio.feelIntensity = info.intensity;
};
studioScene._emitFeelState();

if (uiParam === "0" || uiParam === "false") {
  hud.setUiVisible(false);
}

connection = new ConnectionManager({
  url: wsUrl,
  state,
  onStateChange(connState, detail) {
    hud.applyConnectionState(connState, detail);
  },
  onHello(hello) {
    studioScene.configureFromHello(hello);
    hud.applyHello(hello);
    if (debugParam === "1" || debugParam === "true") {
      hud.setDebugVisible(true);
    }
  },
  onScene(sceneMsg) {
    studioScene.applyScene(sceneMsg);
    hud.applyScene(sceneMsg);
  },
  onStatus(status) {
    studioScene.setBusyTransition(status?.phase === "busy");
    hud.applyStatus(status);
  },
  onStats() {
    // Debug panel updates in rAF
  },
  onReply(reply) {
    if (!reply.ok && reply.error) {
      hud.showReplyError(reply.error);
    }
  },
});

state.onEvent = (ev) => {
  studioScene.handleProtocolEvent(ev);
  audio.handleEvent(ev);
  if (ev.type === EVENT_TYPE.UNLOCK) {
    hud.notifyUnlock(ev.a);
  } else if (ev.type === EVENT_TYPE.ROLLBACK) {
    hud.showToast("Physics recovered");
  }
};

inputCtrl = new InputController({
  canvas,
  scene: studioScene,
  state,
  connection,
  onUserGesture() {
    audio.unlockFromGesture();
  },
  onShortcut(action, arg) {
    if (action === "toggle_debug") {
      hud.setDebugVisible(!hud.debugOn);
    } else if (action === "toggle_settings") {
      hud.setSettingsVisible(!hud.settingsOpen);
    } else if (action === "toggle_help") {
      hud.setHelpVisible(!hud.helpOpen);
    } else if (action === "escape") {
      if (hud.helpOpen) hud.setHelpVisible(false);
      else if (hud.settingsOpen) hud.setSettingsVisible(false);
    } else if (action === "reset") {
      connection.sendCommand({ cmd: "reset" }).catch(() => {});
    } else if (action === "toggle_mute") {
      audio.toggleMute();
    } else if (action === "replay_hit") {
      studioScene.triggerImpactReplay(state);
    } else if (action === "preset") {
      const exists = (state.hello?.presets || []).some((p) => p.id === arg);
      if (exists) {
        connection.sendCommand({ cmd: "set_preset", preset: arg }).catch(() => {});
      }
    } else if (action === "tool") {
      hud.activateToolById(arg);
    }
  },
});

window.addEventListener("resize", () => studioScene.resize());

// Documented test hook surface (§10, tests/e2e/README.md)
window.__squishy = {
  get renderer() {
    return studioScene.rendererInfo;
  },
  get consoleErrors() {
    return consoleErrors;
  },
  get connectionState() {
    return connection.connectionState;
  },
  get currentFrame() {
    return state.drawnFrame;
  },
  get hello() {
    return state.hello;
  },
  getMetrics() {
    const timing = state.getTimingSummary();
    return {
      ...timing,
      snapshotsReceived: state.snapshotsReceived,
      topoEpoch: state.topoEpoch,
      nVerts: state.nVerts,
      nTris: state.nTris,
      nInteriorTris: (studioScene.surfaceBuffers?.interiorIndexCount || 0) / 3,
      connectionState: connection.connectionState,
      currentFrame: state.drawnFrame,
      serverStats: state.stats,
      bodies: state.currSnap ? state.currSnap.bodies : [],
      propsCount: state.interpProps.length,
      markersCount: state.interpMarkers.length,
      eventsCount: state.eventLog.length,
      consoleErrorCount: consoleErrors.length,
    };
  },
  getLatencySamples() {
    return state.latencySamples.slice();
  },
  setCameraPreset(name) {
    studioScene.setCameraPreset(name);
    studioScene.render();
  },
  setCamera(pos, target) {
    studioScene.setCamera(pos, target);
    studioScene.render();
  },
  render() {
    studioScene.render();
  },
  setUiVisible(visible) {
    hud.setUiVisible(Boolean(visible));
  },
  setDebugVisible(visible) {
    hud.setDebugVisible(Boolean(visible));
  },
  setSettingsVisible(visible) {
    hud.setSettingsVisible(Boolean(visible));
  },
  setHelpVisible(visible) {
    hud.setHelpVisible(Boolean(visible));
  },
  selectTool(toolId) {
    inputCtrl.setTool(toolId);
    hud.setActiveTool(toolId);
  },
  sendCommand(payload) {
    return connection.sendCommand(payload);
  },
  getFaceState(bodyId = 0) {
    return studioScene.getFaceState(bodyId);
  },
  getVfxStats() {
    return studioScene.vfx.getStats();
  },
  getFeelState() {
    return studioScene.getFeelState();
  },
  setFeelSettings(partial) {
    studioScene.setFeelSettings(partial, false);
  },
  triggerImpactReplay() {
    return studioScene.triggerImpactReplay(state);
  },
  getRenderStats() {
    return studioScene.getRenderStats();
  },
  getFaceHeadAlignment(bodyId = 0) {
    return studioScene.getFaceHeadAlignment(state, bodyId);
  },
  getHudState() {
    return {
      activeToolId: hud.activeToolId,
      activePresetId: hud.activePresetId,
      toughness: hud.toughness,
      sandboxOn: hud.sandboxOn,
      debugOn: hud.debugOn,
      settingsOpen: hud.settingsOpen,
      helpOpen: hud.helpOpen,
      gravityMode: hud.gravityMode,
      timeScale: hud.timeScale,
      secondBodyOn: hud.secondBodyOn,
      unlockedTools: Array.from(hud.unlockedSet).sort((a, b) => a - b),
      toastText: hud.toastEl && !hud.toastEl.classList.contains("hidden") ? hud.toastEl.textContent : "",
    };
  },
  getAudioStatus() {
    return audio.getStatus();
  },
  runOfflineAudioTest(opts = {}) {
    return runOfflineAudioRenderTest(opts);
  },
  setPointerTarget(clientX, clientY) {
    if (clientX == null || clientY == null) {
      studioScene.setPointerRay(null, null);
      return;
    }
    const ray = studioScene.getRayFromClientPoint(clientX, clientY);
    studioScene.setPointerRay(ray.origin, ray.dir);
  },
  /**
   * Compute projected CSS-pixel coordinates for parts of a body so E2E tests
   * can drive real mouse events onto Boop accurately.
   */
  getBodyScreenBounds(bodyId = 0) {
    const pos = studioScene.surfaceBuffers?.weldedPos || state.interpPos;
    if (!pos || state.nVerts === 0) return null;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    let sumX = 0;
    let sumY = 0;
    let count = 0;
    const partAcc = {};
    for (let i = 0; i < state.nVerts; i++) {
      if (state.body[i] !== bodyId || state.piece[i] === 0xffff) continue;
      const p = studioScene.projectToScreen(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]);
      if (p.x < minX) minX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.x > maxX) maxX = p.x;
      if (p.y > maxY) maxY = p.y;
      sumX += p.x;
      sumY += p.y;
      count++;
      const partId = state.part[i];
      if (!partAcc[partId]) partAcc[partId] = { x: 0, y: 0, n: 0 };
      partAcc[partId].x += p.x;
      partAcc[partId].y += p.y;
      partAcc[partId].n++;
    }
    if (count === 0) return null;
    const partNames = state.scene?.parts || ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"];
    const parts = {};
    for (const [pid, acc] of Object.entries(partAcc)) {
      const name = partNames[Number(pid)] || `part_${pid}`;
      parts[name] = { x: acc.x / acc.n, y: acc.y / acc.n };
    }
    return {
      cx: sumX / count,
      cy: sumY / count,
      minX,
      minY,
      maxX,
      maxY,
      parts,
    };
  },
};

// Connect & start render loop
connection.connect();

let debugTick = 0;
function animate(nowMs) {
  requestAnimationFrame(animate);
  const frame = state.sampleFrame(nowMs);
  if (frame) {
    studioScene.updateFromFrame(state, frame);
    hud.updateFromSnapshotWorld(frame.gravity, frame.timeScale);
    hud.updateImpactVignette(studioScene.vignette.opacity, studioScene.vignette.isTear);
    audio.updateBodies(frame.bodies, frame.dtSec, studioScene.derivedComSpeed);
  }
  studioScene.render();
  if (hud.debugOn && ++debugTick % 6 === 0) {
    hud.updateDebugHud(state, studioScene);
  }
}
requestAnimationFrame(animate);
