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
 * - adds two-finger orbit and pinch zoom for touch screens,
 * - exposes window.__squishyPreview for the headless proof run.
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
// Portrait screens (phones): the default camera is framed for a wide window.
// Move it back along its own line of sight so all of Boop and the floor show.
// main.js defines window.__squishy before DOMContentLoaded fires.
// ---------------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", () => {
  if (new URLSearchParams(window.location.search).has("cam")) return;
  const aspect = window.innerWidth / Math.max(1, window.innerHeight);
  if (aspect >= 1 || !window.__squishy?.setCamera) return;
  const k = Math.min(1.7, Math.max(1, 0.85 / aspect));
  const { pos, target } = CAMERA_PRESETS.default;
  window.__squishy.setCamera(
    pos.map((p, i) => target[i] + (p - target[i]) * k),
    target
  );
});

// ---------------------------------------------------------------------------
// Touch: one finger acts (input.js already handles it as the left button),
// two fingers orbit the camera and pinch to zoom.
//
// input.js orbits on a middle-button drag and zooms on wheel events. When a
// second finger lands, this code releases the one-finger action (as a real
// pointerup) and replays the two-finger centre as a middle-button drag.
// ---------------------------------------------------------------------------

const canvas = document.getElementById("viewport");
const touches = new Map();
let gesture = null; // { lastX, lastY, lastDist }

function centreAndDist() {
  const pts = Array.from(touches.values());
  const cx = (pts[0].x + pts[1].x) / 2;
  const cy = (pts[0].y + pts[1].y) / 2;
  const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
  return { cx, cy, dist };
}

function synth(type, x, y, button, buttons) {
  canvas.dispatchEvent(
    new PointerEvent(type, {
      bubbles: true,
      cancelable: true,
      pointerId: 9999,
      pointerType: "mouse",
      clientX: x,
      clientY: y,
      button,
      buttons,
    })
  );
}

if (canvas && typeof PointerEvent === "function") {
  canvas.addEventListener(
    "pointerdown",
    (ev) => {
      if (ev.pointerType !== "touch") return;
      touches.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      if (touches.size === 2 && !gesture) {
        // End the one-finger action of the first finger, then start an orbit.
        const firstId = Array.from(touches.keys())[0];
        const first = touches.get(firstId);
        canvas.dispatchEvent(
          new PointerEvent("pointerup", {
            bubbles: true,
            pointerId: firstId,
            pointerType: "touch",
            clientX: first.x,
            clientY: first.y,
            button: 0,
            buttons: 0,
          })
        );
        const { cx, cy, dist } = centreAndDist();
        gesture = { lastX: cx, lastY: cy, lastDist: dist };
        synth("pointerdown", cx, cy, 1, 4);
      }
      if (touches.size >= 2) {
        ev.stopImmediatePropagation();
        ev.preventDefault();
      }
    },
    { capture: true }
  );

  canvas.addEventListener(
    "pointermove",
    (ev) => {
      if (ev.pointerType !== "touch" || !touches.has(ev.pointerId)) return;
      touches.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      if (!gesture || touches.size < 2) return;
      ev.stopImmediatePropagation();
      const { cx, cy, dist } = centreAndDist();
      synth("pointermove", cx, cy, -1, 4);
      const dDist = dist - gesture.lastDist;
      if (Math.abs(dDist) > 2) {
        canvas.dispatchEvent(
          new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY: -dDist * 3, clientX: cx, clientY: cy })
        );
        gesture.lastDist = dist;
      }
      gesture.lastX = cx;
      gesture.lastY = cy;
    },
    { capture: true }
  );

  const endTouch = (ev) => {
    if (ev.pointerType !== "touch" || !touches.has(ev.pointerId)) return;
    touches.delete(ev.pointerId);
    if (gesture) {
      ev.stopImmediatePropagation();
      if (touches.size < 2) {
        synth("pointerup", gesture.lastX, gesture.lastY, 1, 0);
      }
      if (touches.size === 0) gesture = null;
    }
  };
  canvas.addEventListener("pointerup", endTouch, { capture: true });
  canvas.addEventListener("pointercancel", endTouch, { capture: true });
}
