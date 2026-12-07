// SPDX-License-Identifier: Apache-2.0
/**
 * Boot module for client/webgpu.html (experimental in-browser WebGPU NeDO solver).
 *
 * Loaded before src/main.js so setSocketFactory() installs LocalHub -> webgpu_worker.js
 * before ConnectionManager.connect(). Existing client modules run unchanged.
 *
 * If WebGPU or a GPU adapter is unavailable, shows a friendly fallback notice
 * with a link to the normal preview (./index.html). If shader-f16 is missing,
 * the worker automatically falls back to FP32 compute pipelines.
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

const proof = {
  bootStartMs,
  socketOpenMs: null,
  readyMs: null,
  fatal: null,
  fallbackShown: false,
  useF16: null,
  workerPerf: null,
  perfHistory: [],
  setVisibility: () => {},
};
window.__squishyWebGpu = proof;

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
    proof.workerPerf = ev.detail;
    if (typeof ev.detail?.use_f16 === "boolean") proof.useF16 = ev.detail.use_f16;
    proof.perfHistory.push(ev.detail);
    if (proof.perfHistory.length > 120) proof.perfHistory.shift();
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
