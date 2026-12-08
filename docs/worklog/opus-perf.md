# Worklog: the web page's speed in Chrome on a fast PC (`perf`)

The owner played the live page (`web-preview-466dbb012e50`) in Chrome on the studio PC and said
that loading and smoothness were very bad. Our Apple M6 checks showed 16.7 ms frames and a 60 Hz
sim, so they did not see it.

## The PC and the method

- Chrome with a window (no headless software renderer). ANGLE D3D11 on an RTX 4080 SUPER (the
  order said a 4070 Ti SUPER; this PC has a 4080 SUPER). Main screen 3440x1440, page 3440x1249,
  device pixel ratio 1, **164 Hz**.
- The window must be maximized and not covered: Chrome draws a covered window at 1 Hz. The check
  maximizes it through CDP and turns off Chrome's occlusion test.
- Loads: a local HTTP/2 server like GitHub Pages (`tests/e2e/perf_server.mjs`: 250 ms before each
  response, gzip, max-age 600). A new profile for the cold load, the same profile for the warm load.
- The check: `python tests/e2e/perf_check.py` (`--dist DIR` serves an older build, `--url` a
  deployed page). It holds when `runs/OWNER_ACTIVE` exists and fails on a software renderer.

## Before and after (the check, the same PC, the same server; perf: 2 runs)

| | main (= live) | perf |
|---|---:|---:|
| Cold load, navigation to the first frame | 10.4 s | **4.8 to 5.2 s** |
| Warm load | 9.0 s | **3.7 to 4.1 s** |
| Range button to the stage at rest | 3.7 s | **0.8 to 1.1 s** |
| Longest frame when the Range opens | 3566 ms | **594 to 643 ms** |
| Boop held still while he moves: Room throw | 56% | **2%** |
| the same: stage 1 flight | 28% | **8%** |
| the same: the card after the run | 98% | **0%** |
| the same: the replay (V) | 100% | **4%** |
| Frame p95 in each window | 6.2 to 8.0 ms | 6.2 ms |

The draw was never the fault: 164 fps, p95 6.2 ms, 1.5 to 3 ms of script a frame.

## The causes and the repairs

1. **The server's files loaded one at a time** after the Python runtime: 22 small files, 0.25 s
   each on GitHub Pages (5.6 s cold, and again on each revalidation). Now they load 8 at a time
   beside the runtime's download (`preview_worker.js`). The 72 JS modules loaded as an import
   waterfall: the page now lists them as `modulepreload` (`build_preview.py`).
2. **Boop held still for 2 or 3 frames, then jumped.** A snapshot with any impact event showed at
   once with no blend, and Boop's contact with the floor makes one nearly each tick. On a 164 Hz
   screen that held each pose 2 or 3 frames. Now only a hard impact (the hit-stop's strength, 0.5)
   skips the blend (`state.js`). The replay showed 60 Hz poses at half speed with no blend: it now
   blends Boop between the recorded frames (`range_replay.js`).
3. **The Range's first open stopped the page 2.9 to 3.6 s**: 69 to 83 shader programs built at
   the first draw, about 40 ms each on ANGLE D3D11 at a first visit. Now the first frame of a new
   look builds its programs in the background (`shader_warm.js`, three.js `compileAsync`). The
   screen keeps the last frame, and the page does not stop.
4. The worker's late ticks waited for a nested timer (4 ms or more). They now wait for a message
   to itself (`preview_worker.js`). A small gain: 51 to 55 ticks a second in long flights.

## Not repaired (the owners)

- **The look** (`range_look/`): `flats.js` `_bake` builds and draws a paint shader at once at the
  first Range open (0.33 s at a first visit). The first door break builds 3 programs and holds
  about 150 ms. A warm-up like `hurt.warm()`, or `compileAsync` before the draw, removes both.
- **The sim**: a long flight costs 25 to 57 ms a tick in parts (the launch, the middle of the
  flight), so the worker gives 0.55 to 0.9 of real time there. A fixed step cannot catch up
  without a physics change.
- **The warm load** (3.7 to 4.1 s) is CPU time: the Python runtime starts in 1.25 s, the import takes
  0.6 s, and the cluster build takes 0.4 s.

## Not proved

- The live page after the deploy: the numbers come from the local HTTP/2 server.
- Other screens and GPUs. The owner gave no detail, so these causes are the ones this PC shows.
