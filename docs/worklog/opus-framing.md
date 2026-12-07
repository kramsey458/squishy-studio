# Work log: the still view fitted to the room

Agent: opus (implementation sub-agent of the orchestrator). Date: 2026-12-06.
Task: with the default settings (still camera, no follow, no shake), Boop is
always in the picture and never behind the HUD, on a desktop and on a phone.
CPU only on this PC (one thread for the preview build). Browser checks on the
M6 helper (`scripts/mac_job.py`, jobs `opus-frame-*`). Git: read-only.

## What was built

| File | Content |
|---|---|
| `client/src/camera_fit.js` | new, pure: the fit. Fixed view direction (yaw 0, pitch 8 degrees down), vertical field of view 22 degrees, lens shift to the centre of the safe area. "Each of the 8 room corners inside the safe area with 8 px" is linear in the camera position, so a small 2D linear program gives the camera height and distance (as close as the fit allows; free slack is centred). Room numbers come from HELLO. |
| `client/src/view_framing.js` | new: safe area from the DOM (top bar, money card, tool bar, tool hint pill, controls hint, preview label, device insets; the pill and the money card are reserved even while hidden or short; floating HUD parts count with `data-safe-area`). Refit at start, on HELLO, on resize and orientation change, and while the HUD settles before the first touch of the scene. Edge arrow, "Find Boop" button (3 s off-screen and 3 s with no input; one cut), Reset returns to the fit. Hook `window.__squishyView`. |
| `client/src/scene.js` | lens and pose split (`_useLens`, `_setPose`), `applyFittedCamera`, `applyLegacyDefaultCamera`, `setCameraPreset("default")` = the fit, `setCamera` = a fixed pose with the old 40 degree lens, zoom-out limit `_zoomMax` = max(2.35, 1.6 x fitted radius), hooks on HELLO, resize and each frame. |
| `client/src/preview_boot.js` | the old ad-hoc phone framing removed (it set a fixed pose at load and would leave the fit). |
| `tests/e2e/test_camera_fit.mjs`, `tests/e2e/fixtures/camera_safe_areas.json` | gate A with three.js itself, on safe areas measured in the browser. |
| `tests/tools_mac/jobs/boop_framing.cjs` | gates A (live), B, C, D, F in Chromium on the M6; also the zoom-out limit, the edge arrow and "Find Boop", and camera shake on top. |
| `tests/e2e/README.md`, `docs/FEEL.md` 6.1 | the hooks; one line on the fitted still view. |

Not changed: `client/src/main.js`, `client/src/input.js`, `client/src/hud.js`
(a small export there was removed again, because the controls pass edits that
file now), the feel rig, the camera shake switch and its default (off).
`client/src/webgpu_boot.js` keeps its own old framing for the WebGPU page.

## Gate D cannot pass with the whole room in view (measured and derived)

Any view that keeps the full room height (1.5 m) inside the safe area shows
Boop (0.40 m) at most 0.40/1.50 of the safe height (orthographic limit; a real
lens gives less, because the front of the room is nearer than Boop). On a
portrait screen the room width (2.4 m) binds, so the limit is 0.40/2.40 of the
safe width. With the HUD as it is:

| Size | Safe area (px) | Boop measured | Limit for any view of the whole room |
|---|---|---|---|
| 1280x720 | top 49, bottom 503 | 14.2 % | 16.2 % |
| 1920x1080 | 56, 849 | 16.5 % | 19.2 % |
| 2560x1080 | 56, 892 | 17.3 % | 20.2 % |
| 390x844 | 60, 489 (width binds) | 6.8 % | 7.4 % |
| 844x390 | 60, 167 | 5.5 % | 6.2 % |
| 768x1024 | 60, 750 (width binds) | 10.9 % | 12.2 % |

With this lens, 18 % needs a HUD of 124 px or less at 1280x720 (now 266),
194 px at 1920x1080 (now 287), 58 px at 844x390 (now 283); on 390x844 and
768x1024 it is not possible even with no HUD. A near-orthographic lens
(6 degrees, pitch 0) would reach 18.5 % and 18.9 % on the two 1080-high
screens only, with the floor seen edge-on; not taken.

Item 2 of the brief (portrait): the full fit is already a fit of the room's
reachable width (the width binds, the height has slack, now centred). 18 % on
390x844 would show only about 1.0 m of the 2.4 m width, and Boop would leave
the picture at each side wall. Kept: the whole width; Boop 6.8 %.

## Runs

- `opus-frame-1`: A, B, C, F pass. Found: the money card grew one line during
  play at 390x844 (safe bottom 530 to 511 px); the edge arrow was suppressed
  when Boop was larger than the safe area even with Boop fully off-screen; in
  portrait the room sat against the top of the safe area. All three fixed.
- `opus-frame-2`: A, B, C, F pass; no HUD change during play; "Find Boop"
  shows after 3 s (97 x 44 px) and one click restores the fit exactly (change 0).
- `opus-frame-3`: also throws at 844x390 and the zoom-out limit. Found: at
  844x390 the money card can wrap when the "Next" button turns bold (safe
  bottom 215 before play, 167 after play). The reserve now measures the button
  bold. Cost: Boop at 844x390 from 8.3 % to 5.5 % of the height.
- `opus-frame-4` (final code, build of the working copy):

| Gate | Measured |
|---|---|
| A (Node, three.js, fixture of run 4) | 8 corners inside at all six sizes, smallest margin 8.000 px (the fit is tight) |
| A (live page) | smallest corner margin 8 px at all six sizes |
| B (4 hard throws, 40 samples each, live HUD) | 0 samples outside. Smallest margin: 1280x720 8.61 px, 390x844 17.71 px, 844x390 8.0 px. Throws reached x -1.2 and +1.2, z -0.8, y 1.5 |
| C (camera world matrix, every frame during B) | max change 0 over 1665, 1663 and 1662 frames; projection matrix 0 too; HUD changes during play 0 |
| D | 14.2, 16.5, 17.3, 6.8, 5.5, 10.9 % (fails; limits above) |
| E | `node --test tests/e2e/*.mjs` 127 of 127; `preview_phone.cjs` (job `opus-frame-phone2`): 0 console errors, 0 failed requests, smallest button 49 x 44 px, no overlap of Boop and HUD, fat-finger grab, second finger, flick, ball tap hit, resume all true |
| F | 0 console errors on the desktop page and on the phone page |

Also measured: zoom-out limit at 390x844: fitted radius 14.82 m, limit 23.71 m;
at the limit the 8 room corners are 80.8 px inside the safe area. Edge arrow
shows after a zoom by hand; "Find Boop" shows after 3 s (97 x 44 px); one
click restores the fitted matrices exactly (change 0). Camera shake on (opt-in):
kick 0.16, the shake moves the view on top of the fit (max change 0.144); 4 s
later the feel rig's own lead-follow still holds an offset of 0.08 (feel rig
not changed).

Not verified: a real phone (iOS Safari, Android Chrome), WebKit (not installed
on the M6), the owner's eye on the farther and smaller view.

## Second pass: the room follows the screen

Brief: the session starts with a room shape that the page picks from the free
space of the screen; the room is fixed for the session; the stand-in must be
correct in each room; replay stays bit-equal; measure the pay in both rooms.

### What was built

| File | Content |
|---|---|
| `client/src/camera_fit.js` | `ROOM_RULE`, `roomBox()`, `pickRoom()` (pure). Landscape (width >= height): the room of today, 2.4 x 1.5 m. Portrait: every room on the 0.1 m grid (width 1.3 to 2.4 m, height 1.5 to 2.6 m, depth 1.6 m) is fitted; of the rooms with Boop within 1 % of the largest, the one with the largest front area (then the larger width). 144 fits, under 5 ms. |
| `client/src/view_framing.js` | `pickRoomForScreen()`: the safe area as before, plus stand-in tool buttons in the empty tool bar (HELLO gives the tools), then `pickRoom()`. `getState().room`. |
| `client/src/preview_boot.js`, `client/src/local_socket.js`, `client/src/preview_worker.js` | the page picks the room once, when main.js opens the socket (the HUD exists then), and sends `{t: "room", width, height}` before `connect`. The worker waits for it before it makes `WebSession` (a connect with no room message = the default room). `window.__squishyPreview.room` holds the pick. |
| `server/protocol.py` | `ROOM_WIDTH_RANGE`, `ROOM_HEIGHT_RANGE`, `ROOM_DEPTH`, `room_box()`, `check_room()`, `quant_for_room()` (room + 0.2 m; the default room keeps the default box exactly). |
| `server/toy_backend.py` | `room_min` / `room_max` keyword arguments (checked; default = the default room); caps room and quant from them. No other change: every wall, ceiling, clamp, snap, sticky plane and reflex already read `_room_min` / `_room_max`. Blocks: the import list and the start of `__init__` only. |
| `server/web_entry.py`, `server/__main__.py` | `WebSession(room_width=, room_height=)`; server start option `--room W,H` (default: the default room). |
| `server/cmdlog.py`, `server/core.py` | the command-log header holds `room` (additive); `replay_cmdlog` refuses a backend with another room. |
| `client/src/scene.js` | `_fitLightsToRoom()`: the key light's shadow box around the 8 room corners and the fill light under the ceiling (the default room keeps the tuned numbers); ceiling softboxes narrower and nearer the middle in a narrow room (they cut through the walls at 1.3 m). |
| `client/src/vfx.js` | the gravity-flip chevrons stay between the side walls (at x = +-0.85 they floated outside a 1.3 m room). |
| `docs/PROTOCOL.md` | room planes at the `HELLO.room` values; `room` and `quant` of another room; `--room`; the command-log header. |
| `tests/server/test_room_shapes.py` | 27 tests in 3 rooms (default 2.4 x 1.5, phone 1.3 x 1.5, narrow and tall 1.3 x 2.6): HELLO room and quant, u16 positions; hard throws and props reach each wall and stay inside; drag past the wall clamps 3 cm inside it; the nail seats on the wall; sticky side wall and ceiling glue; brace, stun and get-up; gravity flip lands on this ceiling; command-log replay bit-equal (twice, and against the session); a log refuses a backend in another room; `WebSession` and `--room`. |
| `tests/server/measure_economy.py` | `--room W,H`. |
| `tests/e2e/test_camera_fit.mjs` | gate A2 with three.js at the six sizes, each in its picked room; the rule's limits, grid and landscape rule; portrait gets a narrower room and a larger Boop; lower bars give a taller room; same screen, same room; a rotation keeps the room and the corners inside. |
| `tests/tools_mac/jobs/room_follows_screen.cjs` | one page load per size; gates A2, B2, C2, D2, F2, G2 in Chromium on the M6; every animation frame of each throw is checked. `boop_framing.cjs` exports its helpers for it. |
| `tests/e2e/README.md`, `docs/FEEL.md` 6.1 | the room pick and its hooks. |

### The room that the rule picks (HUD of today)

| Size | Safe area top/bottom (px) | Room (m) | Boop at rest (measured) | Default room |
|---|---|---|---|---|
| 1280x720 | 49 / 503 | 2.4 x 1.5 (landscape) | 14.2 % | 14.2 % |
| 1920x1080 | 56 / 849 | 2.4 x 1.5 (landscape) | 16.5 % | 16.5 % |
| 2560x1080 | 56 / 892 | 2.4 x 1.5 (landscape) | 17.3 % | 17.3 % |
| 390x844 | 60 / 489 | 1.3 x 1.5 | 11.4 % | 6.8 % |
| 844x390 | 60 / 167 | 2.4 x 1.5 (landscape) | 5.5 % | 5.5 % |
| 768x1024 | 60 / 750 | 1.6 x 1.5 | 15.3 % | 10.9 % |

### Gate D2: the bar heights that allow 18 % (target for the session that lowers the bars)

Bars = top bar + bottom dock together (with today's split), CSS px. Lens as
today (field of view 22 degrees, pitch 7 degrees), room rule as above.

| Size | Bars now | 18 % needs bars of | 13 % needs bars of | No bars at all |
|---|---|---|---|---|
| 1280x720 | 266 | 124 or less | 301 or less | 21.1 % |
| 1920x1080 | 287 | 194 or less | 459 or less | 21.2 % |
| 2560x1080 | 244 | 194 or less | 459 or less | 21.2 % |
| 844x390 | 283 | 60 or less | 155 or less | 20.8 % |
| 768x1024 | 334 | 183 or less | 434 or less | 18.2 % (room 1.3 x 1.7) |
| 390x844 | 415 | not possible | not possible | 11.8 % (room 1.3 x 1.9) |

390x844: 13 % does not hold inside the limits. Best 11.4 % with today's bars;
there the room height limit (1.5 m) stops it (the height binds). With lower
bars the width binds at the width limit (1.3 m): 11.8 % with no bars at all. A
narrower lens or less pitch gives at most 1.2 points more (12.6 % at 8
degrees, pitch 0, floor seen edge-on; not taken). 13 % needs a room width of
1.1 m (13.9 %) or 1.2 m with a depth of 1.2 m (13.2 %). The limits are not
changed.

### Pay (tests/server/measure_economy.py --player varied, 60 s)

| Room | Earned | Rewards | Discoveries | Bought |
|---|---|---|---|---|
| default 2.4 x 1.5 | $89.04 | 65 | 34 | bowling ball |
| phone 1.3 x 1.5 | $110.46 | 101 | 41 | bowling ball, bat |

The phone room pays +24.1 %: inside plus or minus 25 %, near the edge. Cause:
the same flings reach the walls sooner, so more hits, combos and new ways. Not
tuned.

### Run `frame-room-1` (M6, build of the working copy)

| Gate | Measured |
|---|---|
| A2 (Node, three.js) | each size in its picked room: 8 corners inside, smallest margin 8.000 px |
| A2 (live) | smallest corner margin 8 px at all six sizes; HELLO room = the picked room at all six |
| B2 (4 hard throws per size, every animation frame) | 0 frames outside the safe area at all six sizes. Smallest margin: 8.57, 14.96, 17.69, 11.54, 7.99, 9.87 px (sizes in the order of the table above) |
| C2 | camera world and projection matrix change 0 at all six sizes (about 240 to 310 frames per throw) |
| D2 | 14.2, 16.5, 17.3, 5.5 % (18 % not reached; bar targets above); 768x1024 15.3 % (13 % holds); 390x844 11.4 % (13 % not reached; limits above) |
| F2 (390x844, 20 hard throws to the side walls) | 20 of 20 touch a side wall; 0 of 4743 frames outside the safe area; smallest margin 31.9 px |
| G2 | rest and mid-throw screenshots at the six sizes (job output, not in the repository) |
| Rotation | 390x844 to 844x390 and back: same room, mode "fit", corners 8 px inside |
| Console errors | 0 at all six page loads |

The safe area measured before HELLO (stand-in tool buttons) equals the one after
HELLO at five sizes; at 1920x1080 it was 43 px too low (no effect: a landscape
screen keeps the default room whatever the safe area).

Run `frame-phone-1` (`preview_phone.cjs`, same build): 0 console errors, 0
failed requests, smallest button 49 x 44 px, no overlap of Boop and HUD,
fat-finger grab, second finger, flick, ball tap hit Boop, resume all true.

Other checks: `node --test tests/e2e/*.mjs` 138 of 138;
`python -m pytest tests/server -q --deselect tests/server/test_soak.py::test_free_mode_memory_soak`
119 passed, 1 skipped; `scripts/prepush_scan.py --all` clean.

Not verified: a real phone (iOS Safari, Android Chrome) and WebKit (not
installed on the M6); the gravity-flip chevrons and the fitted shadow box in a
narrow room by eye (no screenshot with gravity flip); the HUD of the controls
pass (its tool bar has icons; the stand-in tool buttons of the room pick copy
today's markup, so the pick can be a little off there, and
`window.__squishyPreview.room.safe` against `__squishyView.measureSafeArea()`
shows it).
