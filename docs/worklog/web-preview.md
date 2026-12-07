# Worklog: static web preview (Boop in the browser, no server process)

**Owner:** `neon-client` (with new files in `server/` by permission of the orchestrator)
**Date:** 2026-12-06
**Status:** done. Browser proof: 8 of 9 checks pass. The worker tick-rate check fails only when software rendering shares the CPU (details below).

## What it is

A static folder, `dist/preview/`, that any static file server can serve, also
from a sub-path such as GitHub Pages. The physics runs in the visitor's
browser: Pyodide (CPython 3.14 + numpy 2.4.6 in WebAssembly) in a Web Worker
runs the project's real `server/` code (`ServerCore`, the protocol v1 codec,
`ToyBackend` on the real Boop mesh). The unchanged client talks to it through
an object with the WebSocket interface. The bytes on that "socket" are the
protocol v1 bytes of the live server.

```
page (main thread)                                    Web Worker
┌──────────────────────────────┐   postMessage     ┌───────────────────────────────────┐
│ src/preview_boot.js          │  (ArrayBuffers    │ src/preview_worker.js             │
│   setSocketFactory(hub.open) │   transferred)    │   Pyodide 314.0.8 from jsDelivr   │
│ src/main.js (unchanged)      │ ◄───────────────► │   server/web_entry.py: WebSession │
│   ConnectionManager          │                   │     ServerCore + ToyBackend       │
│     LocalSocket (WS-shaped)  │                   │   wall pacing at tick_hz (60 Hz)  │
└──────────────────────────────┘                   └───────────────────────────────────┘
```

Build it:

```
python scripts/build_preview.py          # -> dist/preview/ (dist/ is already in .gitignore)
```

## Files

| File | What it does |
|---|---|
| `server/web_entry.py` | `WebSession`: a synchronous driver with message-in, message-out. It does the same `ServerCore` calls as `server/runtime.py` for one client: HELLO, STATUS loading with progress, ready burst, `enqueue_raw`, `step_tick_bundle`, close codes 4002/4004 from the transport's wire checks. No asyncio, threads, sockets or file writes. `STANDIN_NOTICE` is the one home of the label text. |
| `client/src/connection.js` | New export `setSocketFactory(factory)`. The default is still `new WebSocket(url)`. |
| `client/src/local_socket.js` | `LocalHub` (owns the worker port, routes by socket generation) and `LocalSocket` (readyState, binaryType, send, close, open/message/close events, `on*` handlers). |
| `client/src/preview_worker.js` | Module worker: loads Pyodide and numpy, fetches `py/manifest.json` and the files in it, imports `server.web_entry` with `server` registered as a bare namespace (so `server/__init__.py`, which imports the socket runtime, never runs), paces ticks, reports `perf` once a second. |
| `client/src/preview_boot.js` | Loaded before `src/main.js`. Sets the socket factory, drives the loading screen during the runtime download, shows a runtime error on that screen, frames the camera for portrait screens, two-finger orbit and pinch zoom, `window.__squishyPreview` for the proof. |
| `client/preview.css` | The always-visible stand-in label, touch help, narrow-screen layout. |
| `scripts/build_preview.py` | Builds `dist/preview/`: the client as is, an `index.html` made from `client/index.html` (three checked insertions), the import closure of `server/web_entry.py` (found by AST, fails on runtime/transport/asyncio/threading/socket), `assets/boop/boop.npz` + `boop.json`, `py/manifest.json` (sizes, SHA-256, a content build id), `.nojekyll`. Deterministic, no network. |
| `tests/server/test_web_entry.py` | 10 CPU tests (below). |
| `tests/e2e/test_local_socket.mjs` | 5 Node tests of the socket, the hub and the factory hook with the real `ConnectionManager`. |
| `tests/e2e/preview_smoke.py` | The browser proof (below). |

There is no hand-written `client/preview.html`: a copy of the 230-line
`client/index.html` would drift. The build makes the preview page from
`client/index.html` and fails if one of its three anchors is not there once.

`client/src/main.js` and the other protected files were not changed. No line
in `main.js` was needed: module scripts run in document order, so the boot
module sets the factory before `main.js` calls `connect()`.

## Decisions

- **Pyodide 314.0.8** (released 2026-11-13, Python 3.14.2, numpy 2.4.6), the
  newest stable. The worker loads `pyodide.mjs` with `import()` from
  `https://cdn.jsdelivr.net/pyodide/v314.0.8/full/`.
- **Tick strategy: unchanged, 60 Hz with 5 substeps**, the ToyBackend values.
  A tick costs 4.3 to 5.0 ms in WebAssembly (below), a quarter of the 16.7 ms
  budget, so no fewer substeps and no 30 Hz mode. The worker paces like
  GameServer "wall" mode: an overrun starts the next tick at once and never
  catches up, so a slow device sees slow motion, not a spiral.
- **Loading bar.** Before Python runs, the worker counts the body bytes of
  every fetch against the known runtime size (16.47 MB uncompressed) and the
  page draws 0 to 85 %. Then `WebSession(load_offset=0.85)` sends real STATUS
  "loading" frames for the rest (backend progress `p` becomes `0.85 + 0.15 p`).
  With the default offset 0 the STATUS bytes equal the live server's.
- **Label.** "Web preview: stand-in physics on the CPU. The real NeDO solver
  runs in the GPU build." is static HTML at the bottom of the page, always
  visible, `pointer-events: none`. HELLO carries `backend_standin: true` and
  `backend: "toy-cpu"` as from the live server.
- **Touch.** `input.js` already uses pointer events and the canvas has
  `touch-action: none`, so one finger grabs and throws. Two fingers: the boot
  module ends the one-finger action and replays the centre of the two fingers
  as a middle-button drag (orbit) and the pinch as wheel events (zoom).
- **Files from the static server are fetched one at a time with 3 attempts.**
  Parallel fetches got `ERR_CONNECTION_REFUSED` from Python's `http.server`
  (listen backlog 5) on Windows.

## Measurements

All on this PC (16 logical processors, Windows), with other work running (CPU
load 64 % before the browser started). Not a timed benchmark: no GPU work,
and `runs/BENCH_ACTIVE` was absent at each run.

| What | Number |
|---|---|
| `ToyBackend` tick, CPython (`WebSession.tick`, 300 ticks) | 1.40 ms |
| Same, Pyodide 314.0.8 in Node 24 (600 ticks after 60 warm-up) | 3.52 ms mean, p95 5.23 ms (first run); 4.28 ms, p95 5.37 ms (second run, PC busier) |
| Same, headless Chromium worker, page with no rendering | 4.75 to 5.29 ms Python, 4.9 to 6.4 ms with framing and postMessage; **60.0 ticks/s** |
| Same, full page with SwiftShader software rendering | 16 to 31 ms: rendering on the CPU takes cores from the worker (proof table) |
| Pyodide start in Node: runtime / numpy / backend init | 1.0 to 1.2 s / 0.2 s / 0.5 s |
| Snapshot size (f32, 1,528 surface vertices) | 18,540 B a tick |
| Bundle | 43 files, 2.24 MB (+ 16.5 MB runtime from the CDN, cached by the browser) |

### Browser proof (`tests/e2e/preview_smoke.py`)

Plain static server (`http.server`) serving `dist/preview/` under
`/squishy-studio/` only (every other path is 404), headless Chromium with
SwiftShader. Desktop page 1280 × 720 with the mouse, then a phone page
390 × 844 (touch, DPR 2) with one-finger drag by CDP touch events.
Results: `tests/e2e/out/preview_smoke.json`; screenshots `preview_ready.png`,
`preview_grab.png`, `preview_thrown.png`, `preview_touch_drag.png`,
`preview_touch_after.png`.

| Check / number | Run A (17:40) | Run B (18:05, PC load 61 % without the browser) |
|---|---|---|
| Reached "ready" | yes | yes |
| Time to ready (page, cold cache, from module start) | 16.96 s | 18.16 s |
| Socket open (runtime + numpy + files loaded) | 16.33 s | 17.36 s |
| Stand-in label visible (desktop and phone) | yes | yes |
| Mouse grab: grab marker, Boop lifted | yes, 73 px | yes, 44 px |
| Throw: Boop centre moved on screen after release | 537 px | 488 px |
| Touch (one finger): grab marker, Boop lifted | yes, 40 px | yes, 65 px |
| Page frames per second (SwiftShader, 1280 × 720) | 20.6 idle, 19.0 in the throw | 20.7 idle, 19.8 in the throw |
| Worker ticks per second (target 60) | 36.0 | **23.9 (check failed: under 30)** |
| Worker tick, mean / p95 (Python part) | 16.8 / 55 ms (Python ≈ 16 ms) | 31.3 / 98 ms (Python 30.5 ms) |
| Console errors (page, workers, client hook) | **0** | **0** |
| Failed requests | 0 | 0 |

The time to ready is mostly WebAssembly compile and Python start on a busy
CPU: the CDN download of the runtime took 0.3 s with curl. The tick-rate check
fails in run B only because SwiftShader draws the 3D scene on the same CPU
cores; the same worker with no rendering on the same PC holds 60.0 ticks/s at
5 ms. When the worker cannot keep up, the simulation runs in slow motion
(wall pacing, no catch-up); it does not stall. 85 % of a tick is
`ToyBackend._step_soft_body` (5 substeps). A faster preview on weak devices
needs fewer substeps, which changes the stand-in physics; that is a decision
for the owner of `ToyBackend` and was not taken.

## Not verified

- A real phone and a real laptop GPU. The proof uses software rendering, which
  takes CPU from the worker; on a GPU the worker number should be near the
  "no rendering" row. The phone check is Chromium's mobile emulation.
- Safari and Firefox. Module workers need Safari 15+ and Firefox 114+.
- GitHub Pages itself. The proof serves the same folder from a sub-path with a
  plain static server; GitHub Pages adds HTTPS and compression only.
- Offline: the runtime comes from jsDelivr. Without it the loading screen
  shows the error and the page stays there (no reconnect loop).

## Deploy (for the orchestrator)

`dist/` is already in `.gitignore`, so no new line is needed. To publish:
build, then push the contents of `dist/preview/` to the Pages branch (or a
Pages artifact). The folder has `.nojekyll`.
