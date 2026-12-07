/**
 * Boot module of the static web preview (dist/preview/index.html).
 *
 * The page loads this module before src/main.js. Module scripts run in
 * document order, so the socket factory is set before main.js calls
 * ConnectionManager.connect(). After that the client runs unchanged: it talks
 * protocol v1 to server/web_entry.py, which runs in preview_worker.js.
 *
 * This module also:
 * - drives the existing loading screen while the Python runtime downloads
 *   (before the in-browser server can send STATUS frames itself),
 * - shows the runtime error on that screen if the runtime cannot start,
 * - pauses/resumes the worker cleanly when the page goes to the background,
 * - frames the camera cleanly for phone/tablet viewports and orientation changes,
 * - exposes window.__squishyPreview for headless proof runs.
 */

import { setSocketFactory } from "./connection.js";
import { LocalHub } from "./local_socket.js";
import { CAMERA_PRESETS } from "./scene.js";

const bootStartMs = performance.now();

const worker = new Worker(new URL("./preview_worker.js", import.meta.url), { type: "module" });
const hub = new LocalHub(worker);
setSocketFactory((url) => hub.open(url));

// ---------------------------------------------------------------------------
// Loading screen during the runtime download
// ---------------------------------------------------------------------------

const loadingDetail = document.getElementById("loading-detail");
const loadingFill = document.getElementById("loading-fill");
const loadingPct = document.getElementById("loading-pct");
let socketOpened = false;

hub.addEventListener("progress", (ev) => {
  if (socketOpened) return;
  const { fraction, detail } = ev.detail;
  const pct = Math.max(0, Math.min(100, Math.round(fraction * 100)));
  if (loadingFill) loadingFill.style.width = `${pct}%`;
  if (loadingPct) loadingPct.textContent = `${pct}%`;
  if (loadingDetail && detail) loadingDetail.textContent = detail;
});

hub.addEventListener("fatal", (ev) => {
  if (loadingDetail) {
    loadingDetail.textContent =
      `The in-browser physics could not start (${ev.detail.detail}). ` +
      "Check the internet connection and reload. The Python runtime comes from cdn.jsdelivr.net.";
  }
  if (loadingFill) loadingFill.classList.add("preview-failed");
});

// ---------------------------------------------------------------------------
// Proof hooks
// ---------------------------------------------------------------------------

const preview = {
  bootStartMs,
  socketOpenMs: null,
  readyMs: null,
  get fatal() {
    return hub.fatal;
  },
  get workerPerf() {
    return hub.lastPerf;
  },
  perfHistory: [],
  setVisibility(hidden) {
    hub.setVisibility(Boolean(hidden));
  },
  setWorkerSlowdown(rate) {
    hub.setWorkerSlowdown(rate);
  },
};
window.__squishyPreview = preview;

hub.addEventListener("perf", (ev) => {
  preview.perfHistory.push(ev.detail);
  if (preview.perfHistory.length > 120) preview.perfHistory.shift();
});

const openSocket = hub.open.bind(hub);
hub.open = (url) => {
  const sock = openSocket(url);
  sock.addEventListener("open", () => {
    socketOpened = true;
    if (preview.socketOpenMs === null) preview.socketOpenMs = performance.now() - bootStartMs;
  });
  // The client handles each message in its own listener, added after this one;
  // so check on the next message after the one that made the client ready.
  const onMessage = () => {
    if (preview.readyMs !== null) {
      sock.removeEventListener("message", onMessage);
    } else if (window.__squishy?.connectionState === "ready") {
      preview.readyMs = performance.now() - bootStartMs;
      sock.removeEventListener("message", onMessage);
    }
  };
  sock.addEventListener("message", onMessage);
  return sock;
};

// ---------------------------------------------------------------------------
// Background / resume lifecycle: pause worker ticks while hidden so returning
// to the tab never causes a catch-up burst or drains phone battery.
// ---------------------------------------------------------------------------

document.addEventListener("visibilitychange", () => {
  hub.setVisibility(document.hidden);
});
window.addEventListener("pagehide", () => {
  hub.setVisibility(true);
});
window.addEventListener("pageshow", () => {
  hub.setVisibility(Boolean(document.hidden));
});

// ---------------------------------------------------------------------------
// Responsive camera framing for phones and tablets (portrait, landscape, and
// rotation). Only adjusts when ?cam= is absent and only at load or when the
// viewport aspect/size changes — never moves the camera during play.
// ---------------------------------------------------------------------------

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
    // Portrait phone / tablet: pull back along view axis so full Boop and room fit cleanly
    k = Math.min(1.65, Math.max(1.05, 0.82 / aspect));
  } else if (h <= 460) {
    // Short landscape phone (e.g. 844x390): pull back slightly so top & bottom bars never touch Boop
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

document.addEventListener("DOMContentLoaded", () => {
  frameCameraForViewport(true);
});

window.addEventListener("resize", () => {
  frameCameraForViewport(false);
});
window.addEventListener("orientationchange", () => {
  setTimeout(() => frameCameraForViewport(true), 80);
});
