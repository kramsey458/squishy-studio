/**
 * Squishy Studio browser entry point.
 *
 * URL parameters (documented in tests/e2e/README.md):
 *   ?cam=default|front|three_quarter|side|top|closeup|tear
 *   ?ui=0|1
 *   ?debug=0|1
 *   ?ws=ws://127.0.0.1:<port>/ws
 */

import { ActFx, farActs } from "./act_fx.js";
import { AudioManager, runOfflineAudioRenderTest } from "./audio.js";
import { ConnectionManager } from "./connection.js";
import { TOUCH_ORBIT_STORAGE_KEY } from "./controls_logic.js";
import { mountPropSize } from "./prop_size.js";
import { mountRoomBuild } from "./room_build.js";
import { mountRange } from "./range_mode.js";
import { RangeSound } from "./range_sound.js";
import {
  SENSES_STORAGE_KEY,
  createDefaultSensesSettings,
  resolveEffectiveSenses,
} from "./feel_logic.js";
import { HudController } from "./hud.js";
import { InputController } from "./input.js";
import { BoopMind } from "./mind.js";
import { BTN, EVENT_TYPE, FAR_FLAG } from "./protocol.js";
import { StudioScene } from "./scene.js";
import { ClientState } from "./state.js";
import { HitVibrationController } from "./touch_haptics.js";
import { VocalTractAnatomy } from "./vocal_tract.js";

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
const sensesParam = params.get("senses");
const phongParam = params.get("phong");

const defaultWsUrl = `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws`;
const wsUrl = wsParam || defaultWsUrl;

const canvas = document.getElementById("viewport");
const aimCanvas = document.getElementById("aim-overlay");
const aimCtx = aimCanvas ? aimCanvas.getContext("2d") : null;
const state = new ClientState();
const studioScene = new StudioScene(canvas);
const boopMind = new BoopMind();
const vocalAnatomy = new VocalTractAnatomy();
const hitVibration = new HitVibrationController();

function resizeAimOverlay() {
  if (!aimCanvas || !aimCtx) return;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const w = Math.max(1, window.innerWidth);
  const h = Math.max(1, window.innerHeight);
  aimCanvas.width = Math.round(w * dpr);
  aimCanvas.height = Math.round(h * dpr);
  aimCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
resizeAimOverlay();

function loadSensesSettings() {
  const defaults = createDefaultSensesSettings();
  try {
    if (typeof localStorage !== "undefined") {
      const raw = localStorage.getItem(SENSES_STORAGE_KEY);
      if (raw) {
        const p = JSON.parse(raw);
        for (const k of Object.keys(defaults)) {
          if (typeof p[k] === "boolean") defaults[k] = p[k];
        }
      }
    }
  } catch {
    // ignore storage errors
  }
  return defaults;
}

const sensesSettings = loadSensesSettings();
if (sensesParam === "0" || sensesParam === "false") {
  sensesSettings.master = false;
} else if (sensesParam === "1" || sensesParam === "true") {
  Object.assign(sensesSettings, createDefaultSensesSettings());
}
if (phongParam === "0" || phongParam === "false") {
  sensesSettings.phongSkin = false;
} else if (phongParam === "1" || phongParam === "true") {
  sensesSettings.phongSkin = true;
}
let effectiveSenses = resolveEffectiveSenses(sensesSettings);
let lastMindOut = null;
let lastVocalMeasure = null;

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

let iosAudioPrimed = false;
function unlockOrResumeAudio() {
  hitVibration.noteUserGesture();
  audio.unlockFromGesture();
  const ctx = audio.ctx;
  if (!ctx) return;
  if (ctx.state !== "running" && ctx.state !== "closed") {
    ctx.resume().catch(() => {});
  }
  if (!iosAudioPrimed) {
    iosAudioPrimed = true;
    try {
      const buf = ctx.createBuffer(1, 1, ctx.sampleRate || 44100);
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.connect(ctx.destination);
      src.start(0);
    } catch {
      // ignore
    }
  }
}

for (const evName of ["touchstart", "pointerdown", "touchend"]) {
  window.addEventListener(evName, unlockOrResumeAudio, { capture: true, passive: true });
}

let touchOrbitEnabled = false;
try {
  if (typeof localStorage !== "undefined") {
    touchOrbitEnabled = localStorage.getItem(TOUCH_ORBIT_STORAGE_KEY) === "1";
  }
} catch {
  // ignore storage errors
}

const CAMERA_BTN_ZOOM_STEP = 220;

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
    if (payload && payload.cmd === "reset") {
      boopMind.onWorldReset();
    }
    connection.sendCommand(payload).catch(() => {});
  },
  onToggleDebug(on) {
    if (connection?.ws && connection.ws.readyState === WebSocket.OPEN) {
      connection.sendCommand({ cmd: "set_debug", on }).catch(() => {});
    }
  },
  onTouchOrbit(on) {
    touchOrbitEnabled = Boolean(on);
    inputCtrl?.setTouchOrbitEnabled(touchOrbitEnabled);
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(TOUCH_ORBIT_STORAGE_KEY, touchOrbitEnabled ? "1" : "0");
      }
    } catch {
      // ignore storage errors
    }
  },
  onCameraZoomIn() {
    audio.unlockFromGesture();
    studioScene.zoomBy(-CAMERA_BTN_ZOOM_STEP);
  },
  onCameraZoomOut() {
    audio.unlockFromGesture();
    studioScene.zoomBy(CAMERA_BTN_ZOOM_STEP);
  },
  onCameraFit() {
    audio.unlockFromGesture();
    studioScene.setCameraPreset("default");
    hud.showToolHintText("View reset to Fit", 1600);
  },
  onAudioToggleMute() {
    audio.toggleMute();
  },
  onAudioVolume(vol) {
    audio.setVolume(vol);
  },
  onAudioMoreSounds(on) {
    audio.setExtraSounds(on);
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
  onSensesChange(partial) {
    setSensesSettings(partial, true);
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
  extraSounds: audio.extraSounds,
});
hud.applyTouchOrbitState(touchOrbitEnabled);

studioScene.onFeelChange = (info) => {
  hud.applyFeelState(info);
  audio.feelIntensity = info.intensity;
  inputCtrl?.pseudoHaptics.setIntensity(info.reducedMotion ? 0 : info.intensity);
  hitVibration.setFeel(info);
};
studioScene._emitFeelState();

function saveSensesSettings() {
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(SENSES_STORAGE_KEY, JSON.stringify(sensesSettings));
    }
  } catch {
    // ignore
  }
}

function applyAllSenses() {
  effectiveSenses = resolveEffectiveSenses(sensesSettings);
  inputCtrl?.setPseudoHapticsEnabled(effectiveSenses.pseudoHaptics);
  hitVibration.setEnabled(effectiveSenses.pseudoHaptics);
  audio.setModalEnabled(effectiveSenses.modalAudio);
  audio.setVocalEnabled(effectiveSenses.vocalTract);
  audio.setMindAudioEnabled(effectiveSenses.mind);
  studioScene.setSensesEnabled(effectiveSenses);
  if (!effectiveSenses.mind) {
    lastMindOut = null;
    studioScene.applyMindOutput(null);
  }
  hud.applySensesState(sensesSettings);
}

function setSensesSettings(partial, persist = true) {
  if (!partial) return;
  for (const k of Object.keys(sensesSettings)) {
    if (partial[k] !== undefined) sensesSettings[k] = Boolean(partial[k]);
  }
  applyAllSenses();
  if (persist) saveSensesSettings();
}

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
    if (hello?.room) audio.setRoomBounds(hello.room.min, hello.room.max);
    hud.applyHello(hello);
    if (debugParam === "1" || debugParam === "true") {
      hud.setDebugVisible(true);
    }
  },
  onScene(sceneMsg) {
    studioScene.applyScene(sceneMsg);
    hud.applyScene(sceneMsg);
    if (Array.isArray(sceneMsg?.mood)) {
      const m0 = sceneMsg.mood.find((m) => m && m.body === 0) || sceneMsg.mood[0];
      if (m0) boopMind.syncServerMood(m0);
    }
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

let totalProtocolEvents = 0;

state.onEvent = (ev, snap) => {
  totalProtocolEvents++;
  studioScene.handleProtocolEvent(ev, snap, state);
  audio.handleEvent(ev, {
    timeSec: snap?.sim_time,
    pos: snap?.pos || state.currSnap?.pos || null,
    nVerts: state.nVerts,
    comVel: studioScene._comVel,
  });
  if (ev.type === EVENT_TYPE.TEAR && effectiveSenses.pseudoHaptics) {
    inputCtrl?.onTearEvent(ev);
    hitVibration.onHit({ magnitude: ev.magnitude, isTear: true });
  } else if (ev.type === EVENT_TYPE.IMPACT || ev.type === EVENT_TYPE.PROP_IMPACT) {
    hitVibration.onHit({
      magnitude: ev.magnitude,
      param: ev.param,
      impactMin: state.hello?.impact_min ?? 0.02,
      isProp: ev.type === EVENT_TYPE.PROP_IMPACT,
    });
  }
  if (ev.type === EVENT_TYPE.IMPACT && effectiveSenses.vocalTract) {
    vocalAnatomy.onImpact(ev);
  }
  if (effectiveSenses.mind) {
    const voiceCues = [];
    boopMind.handleEvent(ev, { activeTool: inputCtrl?.activeTool ?? 0 }, voiceCues);
    for (let i = 0; i < voiceCues.length; i++) {
      audio.playMindVoice(voiceCues[i]);
    }
  }
  if (ev.type === EVENT_TYPE.ROLLBACK) {
    hud.showToast("Physics recovered");
  }
};

inputCtrl = new InputController({
  canvas,
  scene: studioScene,
  state,
  connection,
  touchOrbitEnabled,
  onUserGesture() {
    unlockOrResumeAudio();
  },
  onGuideAction(action) {
    hud.recordGuideAction(action);
  },
  onCameraReset() {
    hud.showToolHintText("View reset to Fit", 1600);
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
      boopMind.onWorldReset();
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

// The room builder of the play room: the Build tool, the pieces and the side scroll (docs/PROTOCOL.md section 11).
const roomBuild = mountRoomBuild({ connection, state, scene: studioScene, hud, input: inputCtrl, audio });
// The Range: hand-made stunt rigs, the one wallet (docs/RANGE.md)
const rangeMode = mountRange({ connection, state, scene: studioScene, hud, canvas, audio, roomBuild });
// The size of a thrown prop: a control next to the active prop tool (docs/PROTOCOL.md section 8.5)
const propSizeCtl = mountPropSize({ hud, input: inputCtrl, state });

window.addEventListener("resize", () => {
  studioScene.resize();
  resizeAimOverlay();
});
window.addEventListener("orientationchange", () => {
  setTimeout(() => {
    studioScene.resize();
    resizeAimOverlay();
  }, 80);
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    hitVibration.reset();
  } else {
    // Prevent spurious watchdog "Server not responding" or giant dt on foreground resume
    if (state.lastSnapshotRecvMs > 0) {
      state.lastSnapshotRecvMs = performance.now();
    }
    state.lastRafMs = 0;
    if (audio.unlocked && audio.ctx && audio.ctx.state !== "running" && audio.ctx.state !== "closed") {
      audio.ctx.resume().catch(() => {});
    }
  }
});
applyAllSenses();
hitVibration.setFeel(studioScene.feelSettings);
inputCtrl.pseudoHaptics.setIntensity(
  studioScene.feelSettings.reducedMotion ? 0 : studioScene.feelSettings.intensity
);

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
  /** Boop's centre in the drawn frame (m), for the proofs: [x, y, z]. */
  get com() {
    return Array.from(studioScene._comPos);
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
      lastFrameMs: state.currSnap ? state.currSnap.frame_ms : 0,
      detachedLimbsCount: state.interpDetachedLimbs.length,
      bodies: state.currSnap ? state.currSnap.bodies : [],
      propsCount: state.interpProps.length,
      markersCount: state.interpMarkers.length,
      eventsCount: state.eventLog.length,
      totalEventsReceived: totalProtocolEvents,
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
    if (payload && payload.cmd === "reset") {
      boopMind.onWorldReset();
    }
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
  getSensesState() {
    return {
      settings: { ...sensesSettings },
      effective: { ...effectiveSenses },
      pseudoHaptics: {
        enabled: inputCtrl.pseudoHaptics.enabled,
        gain: Number(inputCtrl.pseudoHaptics.currentGain.toFixed(4)),
        detent: Number(inputCtrl.pseudoHaptics.currentDetent.toFixed(4)),
        snapTimer: Number(inputCtrl.pseudoHaptics.snapTimer.toFixed(4)),
        grabLatency: inputCtrl.getGrabLatencyStats(),
      },
      audio: audio.getStatus(),
      vocal: lastVocalMeasure
        ? {
            ready: vocalAnatomy.ready,
            volumeRatio: Number(lastVocalMeasure.volumeRatio.toFixed(4)),
            neckAreaRatio: Number(lastVocalMeasure.neckAreaRatio.toFixed(4)),
            intact: lastVocalMeasure.intact,
            squeakLevel: Number(lastVocalMeasure.squeakLevel.toFixed(4)),
            gruntLevel: Number(lastVocalMeasure.gruntLevel.toFixed(4)),
            gaspLevel: Number(lastVocalMeasure.gaspLevel.toFixed(4)),
          }
        : { ready: vocalAnatomy.ready },
      mind: lastMindOut
        ? {
            regime: lastMindOut.regime,
            state: { ...lastMindOut.state },
            gazeTarget: { ...lastMindOut.gazeTarget },
            episodesCount: boopMind.episodes.length,
            toolThreats: Object.fromEntries(boopMind.toolThreat.entries()),
          }
        : { regime: "off" },
      visual: studioScene.getVisualSensesStats(),
    };
  },
  setSensesSettings(partial) {
    setSensesSettings(partial, false);
  },
  getMindState() {
    return {
      enabled: effectiveSenses.mind,
      regime: boopMind.regime,
      trust: Number(boopMind.trust.toFixed(4)),
      valence: Number(boopMind.valence.toFixed(4)),
      arousal: Number(boopMind.arousal.toFixed(4)),
      fatigue: Number(boopMind.fatigue.toFixed(4)),
      dizzy: Number(boopMind.dizzy.toFixed(4)),
      sulkTimer: Number(boopMind.sulkTimer.toFixed(3)),
      toolThreats: Object.fromEntries(boopMind.toolThreat.entries()),
      episodes: boopMind.episodes.slice(),
      lastOut: lastMindOut,
    };
  },
  stepMindDirect(stepInput) {
    if (!effectiveSenses.mind) return null;
    lastMindOut = boopMind.step(stepInput);
    studioScene.applyMindOutput(lastMindOut);
    return lastMindOut;
  },
  resetMind() {
    boopMind.reset();
    lastMindOut = null;
    studioScene.applyMindOutput(null);
  },
  getGrabLatencyStats() {
    return inputCtrl.getGrabLatencyStats();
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
      reflexesOn: hud.reflexesOn,
      touchOrbitOn: hud.touchOrbitOn,
      debugOn: hud.debugOn,
      settingsOpen: hud.settingsOpen,
      helpOpen: hud.helpOpen,
      gravityMode: hud.gravityMode,
      timeScale: hud.timeScale,
      secondBodyOn: hud.secondBodyOn,
      toastText: hud.toastEl && !hud.toastEl.classList.contains("hidden") ? hud.toastEl.textContent : "",
      toolHintText:
        hud.toolHintPill && !hud.toolHintPill.classList.contains("hidden") ? hud.toolHintPill.textContent : "",
      stickySurfaces: Array.isArray(state.scene?.sticky_surfaces) ? state.scene.sticky_surfaces.slice() : [],
    };
  },
  getGuideState() {
    return hud.getGuideState();
  },
  resetGuideForTest() {
    hud.guide.reset();
    hud._renderGuide();
  },
  getCameraState() {
    return {
      pos: [studioScene.camPos.x, studioScene.camPos.y, studioScene.camPos.z],
      target: [studioScene.camTarget.x, studioScene.camTarget.y, studioScene.camTarget.z],
      radius: studioScene.camSpherical.radius,
      theta: studioScene.camSpherical.theta,
      phi: studioScene.camSpherical.phi,
      fov: studioScene.camera.fov,
    };
  },
  projectWorldPoint(x, y, z) {
    return studioScene.projectToScreen(x, y, z);
  },
  getPinMarkers() {
    const markers = state.interpMarkers || state.currSnap?.markers || [];
    return markers
      .filter((m) => m && m.kind === 0)
      .map((m) => ({
        slot: m.slot,
        point: [m.point[0], m.point[1], m.point[2]],
        target: [m.target[0], m.target[1], m.target[2]],
        screenTarget: studioScene.projectToScreen(m.target[0], m.target[1], m.target[2]),
        stretchMm: Math.round(
          Math.hypot(m.point[0] - m.target[0], m.point[1] - m.target[1], m.point[2] - m.target[2]) * 1000
        ),
      }));
  },
  getSlingshotState() {
    return inputCtrl.getSlingshotState();
  },
  getPropsState() {
    return (state.currSnap?.props || []).map((p) => ({
      prop: p.prop,
      kind: p.kind,
      pos: [p.pos[0], p.pos[1], p.pos[2]],
      flags: p.flags,
    }));
  },
  getVattrMax() {
    const vattr = state.vattr;
    if (!vattr || !state.nVerts) return { frost: 0, soften: 0, glue: 0, damage: 0 };
    let frost = 0;
    let soften = 0;
    let glue = 0;
    let damage = 0;
    for (let i = 0; i < state.nVerts; i++) {
      const o = i * 4;
      if (vattr[o] > frost) frost = vattr[o];
      if (vattr[o + 1] > soften) soften = vattr[o + 1];
      if (vattr[o + 2] > glue) glue = vattr[o + 2];
      if (vattr[o + 3] > damage) damage = vattr[o + 3];
    }
    return { frost, soften, glue, damage };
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
  /**
   * The events of the last snapshots (at most 200), after `sinceFrame`. Tests only:
   * tests/e2e/aim_hits.py reads the impacts of a prop on Boop.
   */
  getRecentEvents(sinceFrame = -1) {
    return state.eventLog
      .filter((ev) => ev.frame > sinceFrame)
      .map((ev) => ({ frame: ev.frame, type: ev.type, a: ev.a >>> 0, b: ev.b >>> 0, magnitude: ev.magnitude }));
  },
  /**
   * The drawn surface of one body: world points and their screen points (CSS px), every
   * `stride`-th vertex. Tests only: a script aims at what the player sees.
   */
  getDrawnSurface(bodyId = 0, stride = 1) {
    const pos = studioScene.surfaceBuffers?.weldedPos || state.interpPos;
    if (!pos || state.nVerts === 0) return [];
    const out = [];
    const step = Math.max(1, Math.floor(stride));
    for (let i = 0; i < state.nVerts; i += step) {
      if (state.body[i] !== bodyId || state.piece[i] === 0xffff) continue;
      const x = pos[i * 3];
      const y = pos[i * 3 + 1];
      const z = pos[i * 3 + 2];
      const p = studioScene.projectToScreen(x, y, z);
      out.push({ i, part: state.part[i], w: [x, y, z], s: [p.x, p.y] });
    }
    return out;
  },
  /** The drawn frame number and the last snapshot frame. Tests only. */
  getFrames() {
    return { drawn: state.drawnFrame, last: state.currSnap?.frame ?? -1 };
  },
  /** The size of the active prop tool's prop and its limits. */
  getPropSize() {
    return propSizeCtl.getState();
  },
  /** Set the size of a prop tool's prop (as the size control does). */
  setPropSize(toolId, size) {
    inputCtrl.setPropSize(toolId, size);
    hud._renderTools();
    return inputCtrl.propSize(toolId);
  },
};

// Connect & start render loop
connection.connect();

// Boop's acts on his body (act_fx.js): the glow of a ready pop, the flash and the sound of the pop.
// They run in the room and in the Range, from the state that the server sends.
const actFx = new ActFx();
const actSound = new RangeSound(audio);
const ACT_RING = Object.freeze({ radiusM: 0.55, moreM: 0.45, lifeS: 0.3, color: 0xffe9b8 });
const farActMem = { pop: false, pops: 0 };

function stepActFx(frame) {
  // On the Far Field his TENSE and its pop take the place of the acts (the same look and sound)
  const fx = actFx.step(frame.acts || farActs(frame.far, FAR_FLAG, farActMem), frame.dtSec ?? 1 / 60);
  studioScene.actGlow = actFx.glow;
  studioScene.actFlash = actFx.flash;
  studioScene.actBrace = actFx.brace;
  if (fx.ready) actSound.act("ready");
  if (fx.kick > 0) {
    actSound.act("kick", fx.kick);
    // One ring round him, flat to the camera
    const pos = frame.pos;
    const n = Math.min(state.nVerts || 0, Math.floor((pos?.length || 0) / 3));
    if (n > 0) {
      let x = 0;
      let y = 0;
      let z = 0;
      for (let i = 0; i < n; i += 8) {
        x += pos[i * 3];
        y += pos[i * 3 + 1];
        z += pos[i * 3 + 2];
      }
      const k = 1 / Math.ceil(n / 8);
      const c = [x * k, y * k, z * k];
      const cam = studioScene.camera.position;
      const d = [cam.x - c[0], cam.y - c[1], cam.z - c[2]];
      const len = Math.hypot(d[0], d[1], d[2]) || 1;
      studioScene.vfx.shockwaves.spawn(c, [d[0] / len, d[1] / len, d[2] / len], ACT_RING.radiusM + ACT_RING.moreM * fx.kick, ACT_RING.lifeS, ACT_RING.color, false);
    }
  }
}

let debugTick = 0;
function animate(nowMs) {
  requestAnimationFrame(animate);
  const replaying = rangeMode.isReplaying();
  const frame = replaying ? rangeMode.replayFrame(nowMs) : state.sampleFrame(nowMs);
  if (frame) {
    if (!replaying) inputCtrl.observeFrame(frame, nowMs);

    // Rebuild C6 vocal anatomy & Paper 15 barycentric modal surface before studioScene.updateFromFrame clears state.topoDirty
    if (state.topoDirty && state.nTris > 0) {
      if (state.nVerts === 1528) {
        audio.setSurfaceTriangles(state.tri, state.nTris);
      }
      vocalAnatomy.buildFromTopology({
        tri: state.tri,
        restPos: state.restPos,
        part: state.part,
        piece: state.piece,
        triMaterial: state.triMaterial,
        body: state.body,
        nTris: state.nTris,
        nVerts: state.nVerts,
        bodyId: 0,
      });
    }

    // Step C13 BoopMind from protocol snapshot + local cursor/tool knowledge
    if (effectiveSenses.mind) {
      const headPos =
        frame.anchors && frame.anchors.length >= 3
          ? [frame.anchors[0], frame.anchors[1], frame.anchors[2]]
          : null;
      const headForward = studioScene.getHeadForward(0);
      const cursorPos = inputCtrl.lastCursorWorldPos;
      const cursorVel = inputCtrl.lastCursorVel;
      const cursorSpd = Math.hypot(cursorVel[0], cursorVel[1], cursorVel[2]);
      let gentlePet = false;
      if (headPos && cursorPos && inputCtrl.activeTool === 0 && !(inputCtrl.buttons & BTN.ACT)) {
        const dHead = Math.hypot(
          cursorPos[0] - headPos[0],
          cursorPos[1] - headPos[1],
          cursorPos[2] - headPos[2]
        );
        if (dHead < 0.24 && cursorSpd > 0.04 && cursorSpd < 1.8) {
          gentlePet = true;
        }
      }
      lastMindOut = boopMind.step({
        dt: frame.dtSec,
        body: frame.bodies?.[0] || null,
        headPos,
        headForward,
        props: frame.props,
        activeTool: inputCtrl.activeTool,
        cursorWorldPos: cursorPos,
        cursorVel,
        cursorActing: (inputCtrl.buttons & BTN.ACT) !== 0,
        gentlePet,
        discontinuity: Boolean(frame.discontinuity),
      });
      // His track: at the sling he looks along the aim, in flight where he goes (range_mode.js gazePoint).
      // A threat that he braces for keeps his eyes.
      const rangeGaze = rangeMode.gazePoint?.();
      if (rangeGaze && lastMindOut.gazeTarget?.reason !== "threat") {
        lastMindOut.gazeTarget = { active: true, worldPos: rangeGaze, weight: 1, reason: "ahead" };
      }
      studioScene.applyMindOutput(lastMindOut);
      for (let i = 0; i < lastMindOut.voiceTriggers.length; i++) {
        audio.playMindVoice(lastMindOut.voiceTriggers[i]);
      }
    } else {
      lastMindOut = null;
      studioScene.applyMindOutput(null);
    }

    stepActFx(frame);
    studioScene.updateFromFrame(state, frame);
    hud.updateFromSnapshotWorld(frame.gravity, frame.timeScale, frame.markers);
    hud.updateImpactVignette(studioScene.vignette.opacity, studioScene.vignette.isTear);
    audio.updateBodies(frame.bodies, frame.dtSec, studioScene.derivedComSpeed);
    if (effectiveSenses.modalAudio) {
      const g = frame.gravity;
      const gMag = g ? Math.hypot(g[0], g[1], g[2]) : 9.81;
      audio.updateContinuousContact({
        timeSec: studioScene._lastSimTime,
        dtSec: frame.dtSec,
        pos: frame.pos,
        nVerts: state.nVerts,
        body: frame.bodies?.[0] || null,
        comVel: studioScene._comVel,
        gravityMag: gMag,
      });
    }

    // Stream C6 physical lung-volume & neck-pinch vocal tract when enabled
    if (effectiveSenses.vocalTract && vocalAnatomy.ready) {
      lastVocalMeasure = vocalAnatomy.measureFrame(
        frame.pos,
        state.piece,
        frame.dtSec,
        Boolean(frame.discontinuity)
      );
      const pan = frame.anchors && frame.anchors.length >= 1 ? frame.anchors[0] / 1.2 : 0;
      audio.updateVocalTract(lastVocalMeasure, pan, 0);
    } else {
      lastVocalMeasure = null;
    }
  }
  roomBuild.update(nowMs);
  rangeMode.update(nowMs);
  studioScene.render();
  if (aimCtx && aimCanvas) {
    inputCtrl.drawPropAimOverlay(aimCtx, window.innerWidth, window.innerHeight);
  }
  if (hud.debugOn && ++debugTick % 6 === 0) {
    hud.updateDebugHud(state, studioScene);
  }
}
requestAnimationFrame(animate);
