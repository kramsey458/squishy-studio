# Squishy Studio E2E & Protocol Test Suite

## Quick Start

All Python E2E tools run inside the project virtual environment `.venv\` (Windows).
Playwright browsers live inside `.cache\ms-playwright` so nothing is installed outside
the project folder.

```powershell
# 1. Python protocol v1 reference codec unit tests (also refreshes golden fixtures)
.venv\Scripts\python.exe -m pytest tests/e2e/test_protocol_ref.py -v

# 2. Node cross-codec, client state, reactive face, audio, VFX & impact feel tests
node --test tests/e2e/test_protocol_js.mjs tests/e2e/test_client_state.mjs tests/e2e/test_face_and_audio.mjs tests/e2e/test_vfx_and_ui.mjs tests/e2e/test_feel_layer.mjs

# 3. CPU-only smoke E2E against the mock server (software rendered, NOT valid for gate)
.venv\Scripts\python.exe tests/e2e/harness.py --smoke

# 4. Real-GPU gate E2E (run only when GPU is free and runs/BENCH_ACTIVE is absent)
.venv\Scripts\python.exe tests/e2e/harness.py --headed --url http://127.0.0.1:47800/
```

Exit codes of `harness.py`:
- `0`: pass
- `1`: fail (console error, interaction assertion failure, or missed gate threshold)
- `2`: **invalid** (gate mode detected a non-NVIDIA WebGL renderer; not a test failure)

Filmstrips, the offline audio render WAV (`audio_offline_render.wav`), and the JSON summary are written to `tests/e2e/out/` (ignored by git).

## URL Parameters

The client (`client/index.html`) supports these query parameters for automated
captures and debugging:

| Parameter | Values | Effect |
|---|---|---|
| `cam` | `default`, `front`, `three_quarter`, `side`, `top`, `closeup`, `face_closeup`, `tear` | `default` (also with no `cam`) is the still view fitted to the room and the HUD (`client/src/view_framing.js`). The other names start on a fixed filmstrip camera preset. |
| `ui` | `0` / `false`, `1` / `true` | Hides or shows the HUD overlay (`#hud-root`). |
| `debug` | `0` / `false`, `1` / `true` | Enables the Debug telemetry HUD on connect and sends `set_debug`. |
| `ws` | `ws://127.0.0.1:<port>/ws` | Overrides the WebSocket endpoint (defaults to same host `/ws`). |
| `feel` | `0` / `false`, `1` / `true` | Forces the Impact Feel Layer off (`intensity = 0`) or default on (`intensity = 1.0`). |

## `window.__squishy` Test Hooks

| Property / Method | Type | Description |
|---|---|---|
| `renderer` | `{ vendor, renderer, webglVersion }` | Unmasked GPU strings from `WEBGL_debug_renderer_info` (with standard fallback). |
| `consoleErrors` | `Array<{ source, message, timeMs }>` | Every `console.error`, `window.onerror`, and `unhandledrejection` captured since page load. |
| `connectionState` | `string` | One of `connecting`, `loading`, `ready`, `busy`, `replaced`, `error`, `disconnected`, `not_responding`. |
| `currentFrame` | `number` | Latest `SNAPSHOT.frame` drawn by the render loop. |
| `getMetrics()` | `object` | Returns `frameMsP50`, `frameMsP95`, `frameMsSamples`, `latencyMsP50`, `latencyMsP95`, `latencySamples`, `fps`, `snapshotsReceived`, `topoEpoch`, `nVerts`, `nTris`, `nInteriorTris`, `connectionState`, `currentFrame`, `serverStats`, `bodies`, `propsCount`, `markersCount`, `eventsCount`, `consoleErrorCount`. |
| `getLatencySamples()` | `Array<object>` | Raw latency probe samples (`seq`, `sendMs`, `recvMs`, `drawMs`, `totalMs`, `networkMs`) per §3. |
| `setCameraPreset(name)` | `void` | Switches immediately to one of the named filmstrip cameras and renders. `default` returns to the fitted still view. |
| `setCamera(pos, target)` | `void` | Places camera at `[x, y, z]` looking at `[tx, ty, tz]` (lens of 40 degrees, no fit) and renders. |
| `setUiVisible(bool)` | `void` | Toggles `#hud-root` visibility. |
| `setDebugVisible(bool)` | `void` | Toggles the debug telemetry panel and sends `set_debug`. |
| `setSettingsVisible(bool)` | `void` | Opens or closes the collapsible Settings panel. |
| `setHelpVisible(bool)` | `void` | Opens or closes the keyboard shortcuts Help overlay. |
| `selectTool(toolId)` | `void` | Selects an active pointer tool id locally and updates HUD highlight. |
| `sendCommand(payload)` | `Promise<object>` | Sends a protocol `COMMAND` and resolves with its matching `REPLY`. |
| `getFaceState(bodyId=0)` | `object \| null` | Blended reactive face parameters, `headParked`, active state, blink phase, transient pulses, and local eye gaze. |
| `getVfxStats()` | `object` | Active/peak/total pooled particles, decals, starbursts, dizzy stars, contact shadows, motion trail points, shockwaves, heal/busy transition state, blade trail points, and gravity cues. |
| `getFeelState()` | `object` | Current Impact Feel settings (`intensity`, `cameraShake`, `reducedMotion`), live camera spring offset/FOV/roll, hit-stop state, room shock state, vignette opacity, anticipation level, derived COM speed, and replay buffer status. |
| `setFeelSettings(partial)` | `void` | Updates `{ intensity, cameraShake, reducedMotion }` immediately for testing. |
| `triggerImpactReplay()` | `boolean` | Plays back the last recorded heavy impact window locally at 0.25× speed. |
| `getRenderStats()` | `object` | Current & peak WebGL draw calls, triangles, and active/peak VFX counts. |
| `getHudState()` | `object` | Active tool/preset, toughness, sandbox/debug/settings/help flags, gravity mode, time scale, unlocked tools, and toast text. |
| `getAudioStatus()` | `object` | Live Web Audio unlock state, mute, volume, voice counts, and context state. |
| `runOfflineAudioTest(opts)` | `Promise<object>` | Renders every protocol event type + continuous `tear_progress` ramp in an `OfflineAudioContext` and checks non-silence, peak < 1.0 (no clipping), zero NaN, and voice stealing. |
| `setPointerTarget(x, y)` | `void` | Updates local pointer gaze ray from CSS pixel coordinates (or `null` to clear). |
| `getBodyScreenBounds(bodyId=0)` | `object \| null` | Projected CSS-pixel bounding box and per-part centers (`head`, `torso`, `arm_l`, etc.) so E2E tests can drive real mouse events onto Boop. |

## `window.__squishyView` Test Hooks (still view fitted to the room)

`client/src/view_framing.js` installs these. The default camera is fitted to the
room box from HELLO, the viewport and the safe area (the screen part that the
HUD does not cover). It is fitted again on resize and orientation change only
(and while the HUD settles before the first touch of the scene). Gate A of the
fit: `tests/e2e/test_camera_fit.mjs`. Gates B, C, D and F in the browser:
`tests/tools_mac/jobs/boop_framing.cjs`.

The room follows the screen. The web preview picks the room once, before the
in-browser server starts: `pickRoom()` in `client/src/camera_fit.js` (width
1.3 m to 2.4 m, height 1.5 m to 2.6 m, steps of 0.1 m, depth 1.6 m; a
landscape screen keeps the default room 2.4 x 1.5 m). The worker gives it to
`server/web_entry.py`, and HELLO sends it. A rotation or a resize refits the
camera to the same room. `window.__squishyPreview.room` holds the pick (room
size, rule, model Boop size, and the safe area measured before HELLO with
stand-in tool buttons). The rule in the browser at the six sizes, throws,
rotation and screenshots: `tests/tools_mac/jobs/room_follows_screen.cjs`.

| Method | Type | Description |
|---|---|---|
| `getState()` | `object` | `mode` (`fit` or `manual`), `playStarted`, `userMoved`, `safe`, `room` (`min`, `max` of the session room), `fit` (pose, field of view, lens shift, corner projections, `boopFrac`, `boopFracBound`, `binding`), `boopBox`, `arrowVisible`, `findVisible`, `stats` (refits and their reasons, HUD changes during play, arrow and "Find Boop" counts). |
| `measureSafeArea()` | `object` | Safe area in CSS px (`left`, `top`, `right`, `bottom`, `width`, `height`). The tool hint pill and the money card count even while hidden. |
| `getCameraMatrices()` | `object` | Camera `world` and `projection` matrices (16 numbers each). |
| `projectRoomCorners()` | `Array<{x, y}>` | The 8 room corners projected with the live camera (CSS px). |
| `getBodyWorldBox(bodyId=0)` | `object \| null` | World box (`min`, `max`, m) of one body's drawn vertices. |
| `refit()`, `resetToFit()` | `object`, `void` | Fit again now; return to the fitted view in one cut. |
| `orbitBy(dx, dy)`, `zoomBy(d)` | `void` | The player's own camera control, with no input events (for the edge arrow and "Find Boop" checks). |
