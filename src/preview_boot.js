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
 * - exposes window.__squishyPreview for headless proof runs.
 */

import { setSocketFactory } from "./connection.js";
import { LocalHub } from "./local_socket.js";
import { pickRoomForScreen } from "./view_framing.js";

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
  /** The room picked for this session from the free space of the screen (null = default room). */
  room: null,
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

// The room follows the screen: main.js opens the socket after it has built the
// HUD, so the page measures the free space then and picks the room once. The
// worker starts the in-browser server with it; the room stays for the session
// (a rotation or a resize only refits the camera, client/src/view_framing.js).
let roomSent = false;
function sendRoomOnce() {
  if (roomSent) return;
  roomSent = true;
  let pick = null;
  try {
    pick = pickRoomForScreen();
  } catch (err) {
    console.warn("room pick failed; the default room is used", err);
  }
  preview.room = pick;
  hub.setRoom(pick ? { width: pick.width, height: pick.height } : null);
}

const openSocket = hub.open.bind(hub);
hub.open = (url) => {
  sendRoomOnce();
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

// The frame clock of the worker's ticks: a beat on each animation frame (the screen's refresh, not
// a timer). With Windows' coarse timer a due tick then starts within one frame (preview_worker.js
// onBeat). The page draws nothing while it is hidden, so no beat goes then.
function frameBeat() {
  hub.beat();
  requestAnimationFrame(frameBeat);
}
requestAnimationFrame(frameBeat);

// The still view is fitted to the room and the HUD in client/src/view_framing.js
// (all viewports, on resize and on orientation change).
