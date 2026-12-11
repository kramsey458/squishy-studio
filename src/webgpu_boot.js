// SPDX-License-Identifier: Apache-2.0
/**
 * Boot module for client/webgpu.html (experimental in-browser WebGPU NeDO solver).
 *
 * Loaded before src/main.js so setSocketFactory() installs LocalHub -> webgpu_worker.js
 * before ConnectionManager.connect(). Existing client modules run unchanged.
 *
 * Also drives:
 * - friendly fallback notice (./index.html) when WebGPU or adapter is unavailable
 * - dynamic WebGL2 render-scale adaptation + quiet non-blocking slow-motion cue (never kicks the player out)
 * - real WebGPU device-loss survival: automatic device recreation & state reload, plus one-click Restart if needed
 * - compact, toggleable on-page read-out (starts hidden, toggled by tapping the banner, above Boop)
 * - static responsive camera framing at load/resize/orientationchange only (no automatic camera motion)
 */

import { setSocketFactory } from "./connection.js";
import { LocalHub } from "./local_socket.js";
import { CAMERA_PRESETS, StudioScene } from "./scene.js";

const bootStartMs = performance.now();

const viewportCanvas = document.getElementById("viewport");
const loadingOverlay = document.getElementById("loading-overlay");
const loadingDetail = document.getElementById("loading-detail");
const loadingFill = document.getElementById("loading-fill");
const loadingPct = document.getElementById("loading-pct");
const fallbackOverlay = document.getElementById("webgpu-fallback");
const fallbackDetail = document.getElementById("webgpu-fallback-detail");
const autoSlowMoPill = document.getElementById("webgpu-auto-slowmo");
const deviceLostOverlay = document.getElementById("webgpu-device-lost");
const deviceLostTitle = document.getElementById("webgpu-device-lost-title");
const deviceLostDetail = document.getElementById("webgpu-device-lost-detail");
const deviceLostRestartBtn = document.getElementById("webgpu-device-lost-restart");
const bannerEl = document.getElementById("webgpu-experimental-banner");
const readoutEl = document.getElementById("webgpu-readout");
const readoutCloseBtn = document.getElementById("webgpu-readout-close");

const roAdapter = document.getElementById("wgpu-ro-adapter");
const roPrecision = document.getElementById("wgpu-ro-precision");
const roTier = document.getElementById("wgpu-ro-tier");
const roTicks = document.getElementById("wgpu-ro-ticks");
const roRt = document.getElementById("wgpu-ro-rt");
const roP50 = document.getElementById("wgpu-ro-p50");
const roP95 = document.getElementById("wgpu-ro-p95");
const roFps = document.getElementById("wgpu-ro-fps");
const roScale = document.getElementById("wgpu-ro-scale");

// Prevent permanent WebGL2 freeze if a Windows TDR / GPU reset hits both WebGPU and WebGL2
if (viewportCanvas) {
  viewportCanvas.addEventListener("webglcontextlost", (ev) => {
    ev.preventDefault();
  });
}

// Dynamic WebGL2 render-scale hook on StudioScene (no edits to scene.js / main.js needed)
let activeScene = null;
let currentRenderScale = 1.0;

function computeBaseDpr(w, h) {
  const raw = Math.min(window.devicePixelRatio || 1, 2);
  // On large desktop windows (> 1.5M CSS px, e.g. 2000x994 at 125-150% Windows scaling),
  // cap base DPR to 1.25 so WebGL2 fillrate never starves the concurrent WebGPU solver.
  return (w * h > 1500000) ? Math.min(raw, 1.25) : raw;
}

function applyRendererResolution(scene, scale) {
  const renderer = scene?.renderer;
  if (!renderer) return;
  const w = Math.max(1, window.innerWidth);
  const h = Math.max(1, window.innerHeight);
  const effDpr = Math.max(0.5, computeBaseDpr(w, h) * scale);
  if (Math.abs(renderer.getPixelRatio() - effDpr) > 0.005 || renderer.domElement.width !== Math.round(w * effDpr)) {
    renderer.setPixelRatio(effDpr);
    renderer.setSize(w, h, false);
  }
}

function applyRenderScale(scale, force = false) {
  const clamped = Math.max(0.5, Math.min(1.0, Number(scale) || 1.0));
  if (!force && Math.abs(clamped - currentRenderScale) < 0.01) return;
  currentRenderScale = clamped;
  proof.renderScale = Number(clamped.toFixed(2));
  if (roScale) roScale.textContent = `${Math.round(clamped * 100)}%`;
  if (activeScene) {
    applyRendererResolution(activeScene, clamped);
  }
}

const origSceneRender = StudioScene.prototype.render;
StudioScene.prototype.render = function patchedStudioRender(...args) {
  if (activeScene !== this) {
    activeScene = this;
    applyRendererResolution(this, currentRenderScale);
  }
  return origSceneRender.apply(this, args);
};

const origSceneResize = StudioScene.prototype.resize;
if (typeof origSceneResize === "function") {
  StudioScene.prototype.resize = function patchedStudioResize(...args) {
    activeScene = this;
    const out = origSceneResize.apply(this, args);
    applyRendererResolution(this, currentRenderScale);
    return out;
  };
}
window.addEventListener("resize", () => {
  if (activeScene) applyRendererResolution(activeScene, currentRenderScale);
});

// Pace Three.js main render loop to <= ~60 Hz on high-refresh displays (120/144/165/240 Hz)
// because the WebGPU solver emits at most 60 physics snapshots/sec; avoids flooding Chromium's
// shared GpuMain process with redundant WebGL2 shadow-map frames while keeping 60 Hz panels untouched.
const origRaf = window.requestAnimationFrame.bind(window);
let lastAnimateMs = 0;
let renderedFramesInWindow = 0;
let renderWindowStartMs = performance.now();
let liveRafFps = 0;
let animatePacedSeen = false;

window.requestAnimationFrame = function pacedWebGpuRaf(cb) {
  if (cb && cb.name === "animate") {
    animatePacedSeen = true;
    const step = (nowMs) => {
      if (lastAnimateMs === 0 || nowMs - lastAnimateMs >= 14.0) {
        lastAnimateMs = nowMs;
        renderedFramesInWindow += 1;
        const elapsed = nowMs - renderWindowStartMs;
        if (elapsed >= 500) {
          liveRafFps = (renderedFramesInWindow * 1000) / elapsed;
          renderedFramesInWindow = 0;
          renderWindowStartMs = nowMs;
          proof.rafFps = Number(liveRafFps.toFixed(1));
          if (proof.readoutVisible && roFps) {
            roFps.textContent = `${liveRafFps.toFixed(1)} fps`;
          }
        }
        cb(nowMs);
      } else {
        origRaf(step);
      }
    };
    return origRaf(step);
  }
  return origRaf(cb);
};

// Fallback rAF meter only while waiting for main.js animate() to begin
let rafFramesInWindow = 0;
let rafWindowStartMs = performance.now();
function trackRafFps(nowMs) {
  if (animatePacedSeen) return;
  rafFramesInWindow += 1;
  const elapsed = nowMs - rafWindowStartMs;
  if (elapsed >= 500) {
    liveRafFps = (rafFramesInWindow * 1000) / elapsed;
    rafFramesInWindow = 0;
    rafWindowStartMs = nowMs;
    proof.rafFps = Number(liveRafFps.toFixed(1));
  }
  origRaf(trackRafFps);
}
origRaf(trackRafFps);

const proof = {
  bootStartMs,
  socketOpenMs: null,
  readyMs: null,
  fatal: null,
  fallbackShown: false,
  tooSlowShown: false,
  tooSlowInfo: null,
  autoSlowMo: false,
  slowMoScale: 1.0,
  renderScale: 1.0,
  deviceLostShown: false,
  deviceLostCount: 0,
  deviceRecoveredCount: 0,
  lastDeviceLoss: null,
  readoutVisible: false,
  adapterName: null,
  adapterInfo: null,
  useF16: null,
  rafFps: 0,
  workerPerf: null,
  perfHistory: [],
  setVisibility: () => {},
  setGpuWorkMultiplier: () => {},
  setAdaptTier: () => {},
  simulateDeviceLoss: () => {},
  restartDevice: () => {},
  toggleReadout: (force) => setReadoutVisible(force === undefined ? !proof.readoutVisible : Boolean(force)),
};
window.__squishyWebGpu = proof;

function updateQuietSlowMo(active, scale = 1.0) {
  proof.autoSlowMo = Boolean(active);
  proof.slowMoScale = Number(scale) || 1.0;
  if (!autoSlowMoPill) return;
  if (proof.autoSlowMo) {
    autoSlowMoPill.textContent = `Slow motion · ${proof.slowMoScale.toFixed(1)}×`;
    autoSlowMoPill.classList.remove("hidden");
  } else {
    autoSlowMoPill.classList.add("hidden");
  }
}

function renderReadout(perf) {
  if (!readoutEl) return;
  if (perf) {
    if (roAdapter && perf.adapter_name) roAdapter.textContent = perf.adapter_name;
    if (roPrecision) roPrecision.textContent = perf.precision || (perf.use_f16 ? "fp16" : "fp32");
    if (roTier) {
      roTier.textContent = perf.adapt_tier_name || `T${perf.adapt_tier ?? 0}`;
    }
    if (roTicks && Number.isFinite(perf.ticks_per_s)) {
      roTicks.textContent = `${perf.ticks_per_s.toFixed(1)} /s`;
    }
    if (roRt && Number.isFinite(perf.realtime_ratio)) {
      roRt.textContent = `${perf.realtime_ratio.toFixed(2)}x`;
    }
    if (roP50 && Number.isFinite(perf.tick_ms_p50)) {
      roP50.textContent = `${perf.tick_ms_p50.toFixed(1)} ms`;
    }
    if (roP95 && Number.isFinite(perf.tick_ms_p95)) {
      roP95.textContent = `${perf.tick_ms_p95.toFixed(1)} ms`;
    }
    if (roScale && Number.isFinite(perf.render_scale)) {
      roScale.textContent = `${Math.round(perf.render_scale * 100)}%`;
    }
  }
  if (roFps) {
    const fps = liveRafFps > 0 ? liveRafFps : (window.__squishy?.getMetrics?.()?.fps || 0);
    roFps.textContent = `${fps.toFixed(1)} fps`;
  }
}

function setReadoutVisible(visible) {
  proof.readoutVisible = Boolean(visible);
  if (readoutEl) {
    readoutEl.classList.toggle("hidden", !proof.readoutVisible);
    readoutEl.setAttribute("aria-hidden", proof.readoutVisible ? "false" : "true");
  }
  if (bannerEl) {
    bannerEl.setAttribute("aria-expanded", proof.readoutVisible ? "true" : "false");
  }
  if (proof.readoutVisible) {
    renderReadout(proof.workerPerf);
  }
}

if (bannerEl) {
  bannerEl.addEventListener("click", (ev) => {
    if (ev.target && typeof ev.target.closest === "function" && ev.target.closest("a")) {
      return;
    }
    setReadoutVisible(!proof.readoutVisible);
  });
  bannerEl.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      setReadoutVisible(!proof.readoutVisible);
    }
  });
}
if (readoutCloseBtn) {
  readoutCloseBtn.addEventListener("click", () => setReadoutVisible(false));
}

function showFallback(reason) {
  proof.fatal = reason;
  proof.fallbackShown = true;
  if (loadingOverlay) loadingOverlay.classList.add("hidden");
  if (fallbackDetail) {
    fallbackDetail.textContent =
      `This browser or device could not start the experimental WebGPU neural solver (${reason}). ` +
      "You can still play Boop right now in the normal preview, which works on any browser.";
  }
  if (fallbackOverlay) fallbackOverlay.classList.remove("hidden");
}

function showDeviceLost(info) {
  proof.deviceLostCount = Math.max(proof.deviceLostCount, Number(info?.count) || (proof.deviceLostCount + 1));
  proof.lastDeviceLoss = info;
  const recovering = Boolean(info?.recovering);
  proof.deviceLostShown = true;
  if (deviceLostTitle) {
    deviceLostTitle.textContent = recovering ? "GPU Reset — Reloading" : "GPU Device Reset";
  }
  if (deviceLostDetail && info?.detail) {
    deviceLostDetail.textContent = info.detail;
  }
  if (deviceLostRestartBtn) {
    deviceLostRestartBtn.disabled = recovering;
    deviceLostRestartBtn.textContent = recovering ? "Restarting..." : "Restart Solver";
  }
  if (deviceLostOverlay) deviceLostOverlay.classList.remove("hidden");
}

function hideDeviceLost(info) {
  proof.deviceLostShown = false;
  proof.deviceRecoveredCount += 1;
  if (deviceLostOverlay) deviceLostOverlay.classList.add("hidden");
  if (info?.render_scale) applyRenderScale(info.render_scale);
  if (info?.adapter_name) proof.adapterName = info.adapter_name;
}

function makeSilentSocket(url) {
  const sock = new EventTarget();
  sock.url = url;
  sock.readyState = 0;
  sock.binaryType = "arraybuffer";
  sock.send = () => {};
  sock.close = () => { sock.readyState = 3; };
  return sock;
}

if (typeof navigator === "undefined" || !navigator.gpu) {
  showFallback("WebGPU (navigator.gpu) is not supported in this browser");
  setSocketFactory(makeSilentSocket);
} else {
  const workerUrl = new URL("./webgpu/webgpu_worker.js" + window.location.search, import.meta.url);
  const worker = new Worker(workerUrl, { type: "module" });
  const hub = new LocalHub(worker);
  let socketOpened = false;

  proof.setVisibility = (hidden) => hub.setVisibility(Boolean(hidden));
  proof.setGpuWorkMultiplier = (multiplier) => {
    worker.postMessage({ t: "gpu_load", multiplier: Number(multiplier) || 1.0 });
  };
  proof.setAdaptTier = (tier) => {
    worker.postMessage({ t: "set_tier", tier: tier === null || tier === undefined ? null : Number(tier) });
  };
  proof.simulateDeviceLoss = () => {
    worker.postMessage({ t: "simulate_device_loss" });
  };
  proof.restartDevice = () => {
    worker.postMessage({ t: "restart_device" });
  };

  if (deviceLostRestartBtn) {
    deviceLostRestartBtn.addEventListener("click", () => {
      worker.postMessage({ t: "restart_device" });
    });
  }

  worker.addEventListener("message", (ev) => {
    const d = ev.data;
    if (!d || typeof d !== "object") return;
    if (d.t === "adapt") {
      if (Number.isFinite(d.render_scale)) applyRenderScale(d.render_scale);
      updateQuietSlowMo(Boolean(d.auto_slow_mo), d.slow_mo_scale ?? 1.0);
    } else if (d.t === "device_lost") {
      showDeviceLost(d);
    } else if (d.t === "device_recovered") {
      hideDeviceLost(d);
    }
  });

  worker.addEventListener("error", (ev) => {
    showFallback(ev.message || "WebGPU worker failed to start");
  });

  hub.addEventListener("progress", (ev) => {
    if (socketOpened) return;
    const { fraction, detail } = ev.detail;
    const pct = Math.max(0, Math.min(100, Math.round(fraction * 100)));
    if (loadingFill) loadingFill.style.width = `${pct}%`;
    if (loadingPct) loadingPct.textContent = `${pct}%`;
    if (loadingDetail && detail) loadingDetail.textContent = detail;
  });

  hub.addEventListener("fatal", (ev) => {
    showFallback(ev.detail?.detail || "WebGPU initialization failed");
  });

  hub.addEventListener("perf", (ev) => {
    const d = ev.detail;
    proof.workerPerf = d;
    if (typeof d?.use_f16 === "boolean") proof.useF16 = d.use_f16;
    if (typeof d?.adapter_name === "string" && d.adapter_name) proof.adapterName = d.adapter_name;
    if (d?.adapter_info) proof.adapterInfo = d.adapter_info;
    if (Number.isFinite(d?.render_scale)) applyRenderScale(d.render_scale);
    updateQuietSlowMo(Boolean(d?.auto_slow_mo), d?.slow_mo_scale ?? 1.0);
    proof.perfHistory.push(d);
    if (proof.perfHistory.length > 180) proof.perfHistory.shift();
    renderReadout(d);
  });

  const openSocket = hub.open.bind(hub);
  hub.open = (url) => {
    const sock = openSocket(url);
    sock.addEventListener("open", () => {
      socketOpened = true;
      if (proof.socketOpenMs === null) proof.socketOpenMs = performance.now() - bootStartMs;
    });
    const onMessage = () => {
      if (proof.readyMs !== null) {
        sock.removeEventListener("message", onMessage);
      } else if (window.__squishy?.connectionState === "ready") {
        proof.readyMs = performance.now() - bootStartMs;
        if (window.__squishy?.hello?.backend) {
          proof.useF16 = window.__squishy.hello.backend.includes("f16");
        }
        sock.removeEventListener("message", onMessage);
      }
    };
    sock.addEventListener("message", onMessage);
    return sock;
  };

  setSocketFactory((url) => hub.open(url));

  document.addEventListener("visibilitychange", () => hub.setVisibility(document.hidden));
  window.addEventListener("pagehide", () => hub.setVisibility(true));
  window.addEventListener("pageshow", () => hub.setVisibility(Boolean(document.hidden)));
}

// Static responsive camera framing at load / resize only (never moves during play).
let lastFramedOrientation = null;

function frameCameraForViewport(force = false) {
  if (new URLSearchParams(window.location.search).has("cam")) return;
  if (!window.__squishy?.setCamera) return;
  const w = Math.max(1, window.innerWidth);
  const h = Math.max(1, window.innerHeight);
  const aspect = w / h;
  const orientKey = `${w < h ? "P" : "L"}:${h <= 460 ? "S" : "T"}`;
  if (!force && orientKey === lastFramedOrientation) return;
  lastFramedOrientation = orientKey;

  const { pos, target } = CAMERA_PRESETS.default;
  let k = 1.0;
  let targetY = target[1];
  if (aspect < 1) {
    k = Math.min(1.65, Math.max(1.05, 0.82 / aspect));
  } else if (h <= 460) {
    k = 1.24;
    targetY = 0.21;
  } else if (w <= 900) {
    k = 1.08;
  }

  const adjTarget = [target[0], targetY, target[2]];
  window.__squishy.setCamera(
    pos.map((p, i) => adjTarget[i] + (p - target[i]) * k),
    adjTarget
  );
}

document.addEventListener("DOMContentLoaded", () => frameCameraForViewport(true));
window.addEventListener("resize", () => frameCameraForViewport(false));
window.addEventListener("orientationchange", () => setTimeout(() => frameCameraForViewport(true), 80));
