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
