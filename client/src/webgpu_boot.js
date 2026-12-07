// SPDX-License-Identifier: Apache-2.0
/**
 * Boot module for client/webgpu.html (experimental in-browser WebGPU NeDO solver).
 *
 * Loaded before src/main.js so setSocketFactory() installs LocalHub -> webgpu_worker.js
 * before ConnectionManager.connect(). Existing client modules run unchanged.
 *
 * Also drives:
 * - friendly fallback notice (./index.html) when WebGPU or adapter is unavailable
 * - honest too-slow notice (./index.html) when a GPU cannot keep up even at the lightest tier
 * - compact, toggleable on-page read-out (starts hidden, toggled by tapping the banner, above Boop)
 * - static responsive camera framing at load/resize/orientationchange only (no automatic camera motion)
 */

import { setSocketFactory } from "./connection.js";
import { LocalHub } from "./local_socket.js";
import { CAMERA_PRESETS } from "./scene.js";

const bootStartMs = performance.now();

const loadingOverlay = document.getElementById("loading-overlay");
const loadingDetail = document.getElementById("loading-detail");
const loadingFill = document.getElementById("loading-fill");
const loadingPct = document.getElementById("loading-pct");
const fallbackOverlay = document.getElementById("webgpu-fallback");
const fallbackDetail = document.getElementById("webgpu-fallback-detail");
const tooSlowOverlay = document.getElementById("webgpu-too-slow");
const tooSlowDetail = document.getElementById("webgpu-too-slow-detail");
const tooSlowContinueBtn = document.getElementById("webgpu-too-slow-continue");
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

// Rolling 1-second requestAnimationFrame FPS meter for the read-out
let rafFramesInWindow = 0;
let rafWindowStartMs = performance.now();
let liveRafFps = 0;

function trackRafFps(nowMs) {
  rafFramesInWindow += 1;
  const elapsed = nowMs - rafWindowStartMs;
  if (elapsed >= 500) {
    liveRafFps = (rafFramesInWindow * 1000) / elapsed;
    rafFramesInWindow = 0;
    rafWindowStartMs = nowMs;
    proof.rafFps = Number(liveRafFps.toFixed(1));
    if (proof.readoutVisible && roFps) {
      roFps.textContent = `${liveRafFps.toFixed(1)} fps`;
    }
  }
  requestAnimationFrame(trackRafFps);
}
requestAnimationFrame(trackRafFps);

const proof = {
  bootStartMs,
  socketOpenMs: null,
  readyMs: null,
  fatal: null,
  fallbackShown: false,
  tooSlowShown: false,
  tooSlowInfo: null,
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
  toggleReadout: (force) => setReadoutVisible(force === undefined ? !proof.readoutVisible : Boolean(force)),
};
window.__squishyWebGpu = proof;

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
      return; // Notice / NeDO licence links remain normal links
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

function showTooSlow(info) {
  proof.tooSlowShown = true;
  proof.tooSlowInfo = info;
  if (tooSlowDetail && info?.detail) {
    tooSlowDetail.textContent = info.detail;
  }
  if (tooSlowOverlay) tooSlowOverlay.classList.remove("hidden");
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

  if (tooSlowContinueBtn) {
    tooSlowContinueBtn.addEventListener("click", () => {
      proof.tooSlowShown = false;
      if (tooSlowOverlay) tooSlowOverlay.classList.add("hidden");
      worker.postMessage({ t: "continue_anyway" });
    });
  }

  worker.addEventListener("message", (ev) => {
    if (ev.data?.t === "too_slow") {
      showTooSlow(ev.data);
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
