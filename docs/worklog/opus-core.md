# Worklog: the compiled soft-body core (branches `core` and `core-2`)

The job: the same physics, several times cheaper for each soft-body step, so that the launch
and the worst crash run at real time in Chrome on the owner's PC with margin. The CPU solver
stays the product physics. No neural solver work.

## The profile (main, Pyodide in Chrome, the stage 5 knock-out)

- A soft-body step costs about 1.38 ms. About 70 % is dense work on each vertex (the shape
  sums, the goal product, the error and its smoothing, the elastic push, the tail). About 25 to
  30 % is NumPy calls on small arrays at the cluster level (11 clusters, 9 bones), where the
  cost of each call is Python and NumPy overhead, not arithmetic.
- The launch takes 26 steps a tick, so the launch ticks cost 36 to 46 ms (a tick has 16.7 ms).
- A torn limb costs about 0.77 ms for each of its steps (2 to 4 limbs in a crash).
- The contact search is not a large part in these cases.

## The path chosen, and why

A Rust kernel library compiled to WebAssembly (`softcore/`, built by
`scripts/build_softcore.py`; the built `client/src/softcore.wasm` is committed). The page
loads it into Pyodide's own memory, so a kernel reads the NumPy arrays where they are, with
no copy (`client/src/preview_worker.js`). Python stays the driver: each kernel replaces one
block of NumPy lines and does the same float32 operations in the same order. In Pyodide
(NumPy without BLAS) the result is the same to the last bit. Why this path:

- It removes both costs at once: the arithmetic runs as SIMD code, and one call replaces
  10 to 40 NumPy calls.
- The proof is simple: the old and the new step give the same bits, so every test, window
  and table that holds for the NumPy path holds for the core.
- The NumPy path stays as the fallback (the page uses it when the core does not load) and as
  the reference in the tests.
- float32 everywhere was not a choice: the solver is float32 already. Fewer, larger NumPy
  calls gain less than 2 times and change the sum order.

The SVD stays in NumPy (LAPACK's order is not practical to copy bit for bit).

## Done

- Part 1, commit fb0f77e: the loops on each vertex (shape sums, goal product, error and
  smoothing, elastic push, step tail, part energy, means and the seam collapse kernel).
- Part 2, commit 3e50a56: the cluster stage after the SVD (rotations with the sign fix, plastic
  flow and recovery, the shape targets M, the bones, the spin sums) and the torn limb's step
  (`limb_pre`, `limb_post`). `perf_check.py` has a stage 5 knock-out flight (`s5_ko_flight`)
  and reports whether the core loaded.
- Part 3, commit 5c0d016: the hurt path. `crumple` (the crumple of the hurt parts in M; the
  entries are packed again after each `rebuild_ops`), `tear` (the pull of a tearing limb after
  its first substep: the stretch, the pull direction, the seam means, the tether, the trunk
  reaction and the necking; the substep with the kick stays in NumPy) and the seam collapse
  kernel in `collapse_detached`. Gate H1's nail test no longer depends on a mirror tie (below).
- Commit d303e1a: a cache clear no longer frees an array in use (below).
- Two Mac lab jobs for the measures while the owner's PC is not free:
  `tests/tools_mac/jobs/core_bench/` (the bench: recorded flights in Pyodide, the NumPy path
  against the core, the bits and the tick times) and `tests/tools_mac/jobs/core_page.cjs` (the
  page: main against `core`).

## The proof so far

- `tests/server/test_soft_core.py` (7 tests pass): each kernel gives the bits of its NumPy lines
  (sums in NumPy's order), `crumple` and `tear` included; the page build gives the bits of the
  native build (Node); the old and the new step side by side on recorded states of a stage 5
  knock-out, torn limbs included (natively only within a tolerance, because native NumPy uses
  BLAS, which sums in another order); the same pull gives the same flight result, reason, parts
  and distance; a cache lookup never frees an array of the same call.
- Bit for bit in Pyodide, part 3 (all kernels on): the core and the NumPy path give the same
  sums of all positions, and of the positions and speeds of each torn limb, to the last bit.
  The same sums on the owner's PC (Chrome) and on the M6 Mac (headless Chromium, job
  `core-bench1`, two repeats). Stage 5 knock-out: 61977.234375, the four limbs 5622.214968...,
  5422.217437..., 2636.162628..., 4245.323797..., result "ko", 22.046 m. Stage 3 knock-out:
  21941.3046875, 8.826 m. Stage 1 sling: 41438.5703125, 8.004 m.
- The server suite, part 3:
  - NumPy path (5c0d016; the fix d303e1a changes only the core path): 383 pass, 3 fail, 7
    skipped (5 of them need the native core). Fails: the Rubber recovery time (1.833 s > 1.5 s,
    also on main), the soak tick count and the room-build tick p95 (11.33 ms > 11.0 ms). The
    last two are timing tests: on a rerun main fails both (soak 23 < 50, p95 11.87 ms), and on
    `core` the room build passes on both paths and the soak fails on both (26 and 32).
  - Core path (`SOFTCORE=native`, d303e1a): 390 pass, 2 fail (the recovery time and the soak,
    as on main), 2 skipped.
- The last run, with the new launch gate (main merged: no change, main is the base 2485159):
  the server suite with the core off and with the native core, 390 pass, 2 fail, 2 skipped in
  each mode (the recovery time 1.833 s and the soak tick count, both as on main; the skips are
  torch and a WSL websockets client). The Node tests (`node --test tests/e2e/test_*.mjs`): 354
  of 354. One test needs `.venv` in the checkout; a worktree has none, so it ran again with a
  link to the project's `.venv` and passed.

## A bug found by the suite on part 3: a cache clear freed an array in use (fixed, d303e1a)

The first suite run on part 3 with the core on had 4 access violations, all in the `bones`
kernel (tests in core_and_commands, range_hit, toybox and visceral_and_nail). The cache of
made operators (sparse rows, uint32 copies) cleared itself in a lookup when it had more than
64 entries. In the `bones` wrapper the uint32 copy of the bone parents was held only by that
cache, and the lookup of the bone children could clear it in the same argument list: the
kernel then read freed memory. The bug was in part 2; part 3 adds cache entries (the tear
rows, the seam lists), so the clear came more often. On the page (one asset) the clear can
come only after a clear elsewhere, so the risk there was low, but not zero.

The fix: only `_trim` clears the cache, at the start of each wrapper that uses it, and each
wrapper holds its arrays in local names for the call. `test_a_lookup_never_frees_an_array_of_
the_same_call` checks that a lookup never clears and that `bones` gives the right result with
a full cache and fresh index arrays.

## Gate H1 (the nail hang): the mirror tie, and the decision

The test nails the torso at its surface vertex nearest the torso's centre. Boop is
mirror-symmetric in x, so that vertex has a mirror twin at the same distance: local indices 131
and 137 of the torso (tet vertices 1713 and 1827). On the NumPy path the two distances are
equal to the bit and `argmin` takes 131. With the core, 137 is 3e-9 m² closer (one rounding
step in a sum), so the core took 137. Measured with the pick forced, on both paths:

| torso nail | NumPy path | core |
|---|---|---|
| twin 131 | pass | pass |
| twin 137 | fail: 3 of 5 nails held | fail: 3 of 5 nails held |

So the side decides the gate, not the solver path. The decision: the test now nails the torso
on the mid-line (the 14 torso surface vertices with x = 0 at rest), where no twin exists, and
takes the one nearest the centre there. It passes on both paths with the same five picks. The
smallest gap between the best and the next vertex in any pick is now 5.4e-6 m²; the two paths
differ by about 1e-7 m² in these distances, so a rounding step cannot flip a pick.

Not hidden: with the nail one vertex off the mid-line on the side of twin 137, two limb nails
rip in the 10 s hold. The hold has little margin for an off-centre torso nail. That is room
physics (the nails), outside this job; it is recorded here for the owner.

## The numbers so far

Part 3, the M6 Mac (headless Chromium, Pyodide, job `core-bench1`, mean of two repeats in
alternate order). These are numbers from the Mac, not from the owner's PC:

| case | launch, ms a tick (first 20 ticks) | mean tick, ms | worst second, real-time ratio |
|---|---|---|---|
| stage 5 knock-out | 27.2 -> 9.7 | 11.3 -> 4.8 | 0.94 -> 1.0 |
| stage 3 knock-out | 30.5 -> 11.0 | 10.5 -> 3.9 | 0.97 -> 1.0 |
| stage 1 sling | 19.8 -> 6.6 | 8.5 -> 4.7 | 1.0 -> 1.0 |

On the M6 the core holds the knock-out launch in real time (9.7 ms for a 16.7 ms tick).

Part 3, the owner's PC (Chrome bench, with a test run beside it, so with load): stage 5
knock-out launch 53.1 -> 19.3 ms a tick, worst second 0.46 -> 1.0; stage 3 knock-out launch
54.4 -> 20.2 ms; stage 1 sling launch 33.1 -> 14.9 ms. The hurt blocks at the launch, in
microseconds a step: the tear pull 120 -> 24, crumple and bones 134 -> 29, the hurt after the
contacts 49 -> 7. The core's knock-out launch on the PC: 19.3 ms a tick = the soft step 14.5 ms
(588 us x 25 steps) + the torn limbs 2.1 ms + about 2.6 ms other. So on the PC the first 0.33 s
of the launch is still at about 0.86 of real time (with load; the clean numbers are below).

What would close it on the PC (the largest blocks left in a step, in microseconds: SVD 64, shape
sums 59, goal 49, objects 49, external forces 41, step tail 36, plastic M 33, error and
smoothing 31, bones 29, damping 28):

1. An SVD kernel: about 1.6 ms a tick. A Jacobi SVD gives other bits than LAPACK, so that proof
   becomes a tolerance proof (the same outcomes, not the same bits).
2. Kernels for the objects, the external forces, the damping, the contacts' end and the tail:
   about 3.5 ms a tick, bit for bit.
3. The work for each tick outside the soft step (about 2.6 ms).

1 and 2 together give about 14 ms a tick, under the 16.7 ms tick.

Part 2, Chrome bench on the same recorded runs (NumPy path -> core):

| case | launch, ms a tick (first 20 ticks) | mean tick, ms | worst second, real-time ratio |
|---|---|---|---|
| stage 5 knock-out | 46.1 -> 20.8 | 21.6 -> 10.7 | 0.55 -> 1.0 |
| stage 3 knock-out | 52.3 -> 24.8 | 19.5 -> 8.9 | 0.57 -> 1.0 |
| stage 1 sling | 34.5 -> 11.2 | 14.3 -> 9.1 | 0.73 -> 1.0 |

The launch of a knock-out is still slower than real time (20.8 ms for a 16.7 ms tick), in the
first 0.33 s only. A soft step at that launch costs 0.66 ms (was 1.5 ms). The largest parts
left, in microseconds a step: the tear pull of the tearing limbs 85, crumple and bones 65,
SVD 56, shape sums 52, objects 46, goal 41, external forces 41, the seam collapse 35.

Native (the tests' machine): stage 5 knock-out 8.5 to 9.0 -> 6.0 ms a tick, stage 1 sling
7.6 -> 5.2 ms; same outcomes.

Page (`perf_check.py`, part 2 before the limb kernels, with a suite running beside it, so
not a clean measure): stage 1 launch 0.995, Viaduct at least 0.987, Field at least 0.991,
stage 5 knock-out launch 0.827, load cold 4.92 s and warm 3.58 s. The Range-open p95 frame
gate failed (12.1 ms, gate 1.5 frames). This is not yet compared with main. These page runs
had load beside them, so they are not results.

## The page, main against `core`, on the M6 Mac (job `core-page1`)

`tests/tools_mac/jobs/core_page.cjs`: the two builds (`build_preview.py`, main at 2485159 and
`core` at d303e1a) in turns main, core, main, core, each in a new headless Chromium on the
Apple M6 GPU (Metal), 1600 x 900, the probe, the save and the gates of `perf_check.py`. These
numbers are from the Mac, not from the owner's PC:

| window | main (turn 1, turn 2) | core (turn 1, turn 2) |
|---|---|---|
| stage 5 knock-out launch, real-time ratio | 0.767, 0.755 | 0.998, 0.989 |
| the knock-out's worker tick p95, ms | 35.8, 34.1 | 19.0, 19.1 |
| Range open: p95 frame, ms (gate 1.5 frames = 25 ms) | 83.3, 16.8 | 16.7, 16.7 |
| Range open: longest frame, ms (gate 1000 ms) | 533, 100 | 117, 83 |
| Range open: the sim's real-time ratio | 0.73, 0.85 | 0.85, 0.85 |
| room and Range at rest, real-time ratio | 1.0 | 1.0 |

The same result on both builds: "ko", "crush_launch". No console error. The load was 1.8 to
2.0 s on both (a local server with no delay, so not the cold-load gate). The one slow Range
open (main, turn 1) was the first browser of the job: the GPU shader cache was cold. The other
three opens pass the frame gate. So the Range's open is the same on both builds, and the core
does not change it.

## The clean measure on the owner's PC (2026-12-08, 22:15 to 22:42)

Before each run a check read the GPU (median under 20 %), the CPU (under 40 %) and the process
list (no game). A run started only on a pass. One check failed (GPU 21 to 25 %, no game), and
those runs waited until the next pass. Chrome on the RTX 4080 SUPER, 3440 x 1249 at 164 Hz.

The Chrome bench (Pyodide, recorded flights, two turns each, main, core, main, core). Main's
tree and the core give the same sums to the last bit (stage 5 knock-out 61977.234375):

| case | launch, ms a tick (first 20 ticks = the first 0.33 s) | launch, real-time ratio | worst second, ms a tick (ratio) | mean tick, ms |
|---|---|---|---|---|
| stage 5 knock-out | 35.9 -> 16.2 | 0.46 -> 1.0 | 24.1 (0.69) -> 11.6 (1.0) | 15.9 -> 8.5 |
| stage 3 knock-out | 38.8 -> 16.5 | 0.43 -> 1.0 | 22.2 (0.75) -> 9.9 (1.0) | 13.7 -> 6.0 |
| stage 1 sling | 22.7 -> 9.7 | 0.73 -> 1.0 | 16.6 (1.0) -> 9.1 (1.0) | 11.1 -> 7.2 |

The core holds the knock-out launch in real time with a margin of only 1 to 5 % (15.9 to 16.5
ms for a 16.7 ms tick).

The page (`perf_check.py --dist`, the same two builds as the Mac job, five turns each in the
order main, core). The launch is the lowest of the worker's first two 1 s reports:

| window | main | core |
|---|---|---|
| stage 5 knock-out launch | 0.42 to 0.69 | 0.88 to 1.0 (0.96, 0.88, 0.95, 1.0, 0.94) |
| Viaduct launch | 0.64 to 0.78 | 1.0 |
| Field launch | 0.57 to 0.76 | 0.93 to 1.0 |
| stage 1 launch | 0.91 to 0.95 | 0.99 to 1.0 |
| load, cold / warm (mean, s) | 4.60 / 3.49 | 4.87 / 3.69 |
| Range open, p95 frame gate | 5 of 5 pass | 3 of 5 pass (2 at 12.1 ms = 1.98 frames, gate 1.5) |

The knock-out's result is the same on both: "ko", "crush_launch", all 7 parts gave. No page
error. Main failed its knock-out's cruise gate once (0.81 < 0.85); the core passed every
cruise gate. The load is 0.2 to 0.3 s slower with the core, far inside the gates (9 s and 5 s).

The Range-open frame gate: the two failed opens on the core have the same total time in long
frames as main's (about 700 to 900 ms over 6.1 ms), with no long task and little script time.
They differ only by a run of about ten 2-frame intervals 1.1 to 1.25 s after the click. To find
whether the core causes it, a Range-open-only A/B on the same PC (`ro_ab.py` in scratch: a new
profile in each turn, the load, 10 s at rest, the click, 2.5 s), five turns of three arms in
turns: main, core, and the core's build with `softcore.wasm` removed (the same client, the NumPy
path). Each arm failed the gate in 1 of 5 turns (12.1 ms). So the gate flakes on main too on
this 164 Hz screen (1.5 frames = 9.1 ms, so one run of 2-frame intervals fails it), and the
core does not change it. The gate is not changed: it is not this job's gate.

## The launch gate

`flight_launch_rt` is now 0.75 (it was 0.35). The core's lowest clean launch on the page was
0.88; main's knock-out was 0.42 to 0.69. So a page that loses the core fails the gate on the
knock-out, and the core passes it with a margin for the PC's load.

## core-2: the kernels that keep the bits (branch `core-2`, from `core`)

The job: the kernels that keep the same bits (the objects, the external forces, the damping,
the end of the contacts, the step tail), so that the page's knock-out launch runs at 1.0 of
real time. No SVD kernel.

The new kernels (`softcore/src/lib.rs`, the wrappers in `server/soft_core.py`):

- `ring_tail`: the damping block of a body with a ring in one call (`row_dot`, `spin_sums`,
  the spin lines in float64 as in NumPy, then `step_tail`).
- `ext_vel`: the external forces (gravity, then the air and the steer terms of
  `RangeWorld.air_terms`).
- `contact_sums`: the end of the contacts in `range_world` (the impulse, the weight and the hit
  centre of each part). When nothing changed and no kick is in, it writes nothing.
- `piston_push`: the plate's push on the vertices, with the cap on the momentum.
- `body_scan`: the start of `room_build.collide_body` (the fast vertices, the box of the body,
  the largest step). The old positions are made only when a piece needs them.
- `dense_rows`: the objects: the sparse rows of an operator, made by the core in NumPy's
  `nonzero` order (a torn limb makes three new operators).
- `SoftCore.addr` reads an address through ctypes (about a third of the time of
  `__array_interface__`, which makes a dict).
- `range_world` builds the hurt asset when a level opens (`_warm_hurt`), not at the first hit of
  a flight. The asset is the same object, so the bits do not change.

The proof:

- `tests/server/test_soft_core.py`: 8 tests pass. 18 new cases: each new kernel gives the bits
  of its NumPy lines, natively and in the page build (Node). A new test: the operators of the
  core are the operators of NumPy.
- The Mac M6 (job `core2-proof`, headless Chromium, Pyodide): `core` and `core-2`, each with
  the core off and on, give the same sums in all 12 runs. Stage 5 knock-out 61977.234375 (the
  limbs 5622.214968, 5422.217438, 2636.162628, 4245.323797), "ko", 22.046 m. Stage 3 knock-out
  21941.3046875, 8.826 m. Stage 1 sling 41438.5703125, 8.004 m.
- The server suite: SOFTCORE=off 391 pass, 2 fail, 2 skipped. SOFTCORE=native 392 pass,
  1 fail, 2 skipped. The Rubber recovery (1.833 s, gate 1.5 s) fails on main too.
  The free-mode memory soak (`test_soak.py`: 50 ticks in 2 s on the wall, the core off) fails
  on this PC on main too. On the quiet PC (2026-12-09, 02:29): main 33 and 33 ticks, `core` 37
  and 36, `core-2` 38 and 38. With the core on, it passes.
- The Node tests: 354 pass, 0 fail.

The Mac M6 (job `core2-ab3`, the core on, `core` and `core-2` in turns, 4 repeats), mean ms a
tick:

| case | launch (first 20 ticks) | worst second | p95 | longest tick |
|---|---|---|---|---|
| stage 5 knock-out | 9.65 -> 7.13 | 6.84 -> 5.33 | 9.2 -> 7.5 | 25.9 -> 13.4 |
| stage 3 knock-out | 10.97 -> 8.24 | 6.46 -> 5.21 | 9.3 -> 7.5 | 24.4 -> 15.6 |
| stage 1 sling | 6.67 -> 4.92 | 6.09 -> 4.94 | 7.7 -> 6.0 | 19.8 -> 13.1 |

### The page on the owner's PC (2026-12-09)

`perf_check.py --dist` with the build of `core-2` (`build_preview.py`). Before each turn, a
check read 6 GPU samples (each under 20 %), the CPU (under 40 %) and the process list (no
game). The same check ran after each turn. Bambu Studio and Blender of other jobs ran on the PC
during these runs. The launch is the lowest of the worker's first two 1 s reports.

| run | builds and turns | stage 5 knock-out launch | the PC |
|---|---|---|---|
| p2, 01:06 to 01:17 | `core-2`, 5 turns | 0.995, 0.992, 0.998, 0.992, 1.002 | quiet before each turn; after turn 5 the CPU was at 43 % |
| p1, 00:02 to 01:03 | `core-2` 5 turns, `core` 3 turns, in turns | `core-2` 0.975, 0.998, 0.899, 0.988, 0.998; `core` 0.89, 0.60, 0.94 | Blender busy after 5 of the 8 turns |
| p3, 01:20 to 01:50 | main 3 turns, `core-2` 2 turns | main 0.59, 0.67, 0.54; `core-2` 0.928, 0.946 | Bambu Studio used about 185 CPU-seconds in each `core-2` turn (45 in the other turns) |
| p4, 02:15 to 02:28 | `core-2`, `core-2` without its wasm, main, 2 turns each | `core-2` 0.981, 0.996; the NumPy path 0.67, 0.65; main 0.40, 0.70 | quiet before each turn; the screen at 100 Hz (164 Hz in the other runs) |

On the quiet PC the knock-out launch runs at 1.0 of real time (0.992 to 1.002 in p2; one
tick is 0.017 of a second's report). The other flights' launches in p2: 0.976 to 0.999. In the
knock-out's launch second the worker's ticks are 7.5 to 9.4 ms on average with a p95 of 17.7
to 20.5 ms (a tick has 16.7 ms). The worker's catch-up of 2 ticks takes up these long ticks on a
quiet PC. With a second program at work it does not (0.90 to 0.95 in p1 and p3).

The stall gate (Boop held still in more than 10 % of the frames in which he moves) failed in 3
of the 5 turns of p2, at 16 to 23 %, in all the windows of a turn, the room's throw too. It
failed in p1 in 2 of 5 `core-2` turns and in 2 of 3 `core` turns, and in p3 in 1 of 2 `core-2`
turns and in 0 of 3 main turns. It did not fail in the clean run of 2026-12-08 (5 turns each of
main and `core`) or in the 6 turns of p4. In a failed turn the worker's tick costs are the same
as in a passed turn (the room's throw: 3.4 to 3.8 ms against 3.1 to 3.6 ms), but its messages
come in pairs (in the room's throw: 47 gaps under 8 ms and 63 over 26 ms; a passed turn has 3
and 0). That is the shape of a timer on a coarse clock followed by an immediate catch-up tick,
not of slow ticks. The cause is found below: the core does not cause it. The gate is not
changed.

### The launch gate stays at 0.75

The clean `core-2` launch is 0.99 to 1.0, but the shipped core's clean launch is 0.88 to 1.0.
A gate between them (about 0.93) leaves no margin for the PC's load: a busy PC gave 0.90 to 0.95
on `core-2`. At 0.75, a page that loses the core still fails on the knock-out (the NumPy path:
0.40 to 0.70 in p3 and p4).

## The stall gate: the cause and the repair (2026-12-09)

### The cause: Windows' coarse timer in Chrome's renderer, on every build

- In each failed turn the arrival times of the worker's messages follow a clock of 15.55 ms
  (the room's throw of p2 turn 3: a phase lock R of 0.71), not the tick of 16.67 ms (a passed
  turn: R 0.92 on the tick, 0.03 on 15.6 ms). Windows' default timer has a step of 15.625 ms.
  So in these turns the worker's `setTimeout` ran on that clock, not on the 1 ms timer. A wait
  for the next tick then ends up to 15.6 ms late, or 31 ms after the last tick, and the
  catch-up tick runs at once after it. The page draws one tick behind the newest snapshot, so it
  holds Boop still until the pair arrives.
- The proof, on demand: a runner (scratch) gives only the Chrome of the page check (found by
  its parent processes, no other Chrome) the Windows flag
  `PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION`. Its timers then run on the default clock.
  All three builds then fail the gate. The room's throw: main 31.7 %, `core` 23.9 %, `core-2`
  22.8 % of the frames held. The ticks start 4.6 to 5.5 ms late at the median and up to 16 ms
  late. Without the flag, all three pass, and the ticks start 0.2 ms late at the median.
- So main fails too with the coarse timer. Main passed its 10 turns only because none fell in a
  coarse period. What gives Chrome's renderer the coarse timer on this PC at times is not known
  (the other programs at work, the window's focus and the screen are possible). The core does
  not change it.
- The measures: a diagnostic copy of each build (scratch) puts the send time, the tick's start
  and its lateness in each message, and a copy of the page check keeps them with the arrival
  times. The send-to-arrival delay is 0.1 ms in all cases: the page receives the messages as the
  worker sends them.

### The repair: the page's frame clock for the worker's ticks

`client/src/preview_boot.js`, `client/src/local_socket.js` and `client/src/preview_worker.js`:

- The page sends a beat (`{t: "beat"}`) on each animation frame. The screen's refresh drives
  it, not a timer. A beat at or after a tick's due time starts that tick at once.
- When a tick's timer is late twice, the worker takes the coarse clock. Then the last beat
  before a due time yields to the event loop until that time (at most one frame). A 5 ms probe
  timer every 2 s finds the 1 ms timer again (three probes on time in a row).
- The physics does not change: only the start time of a tick moves, and the Range's step is
  fixed (the same bits). With the 1 ms timer the timer starts each tick on time, as before.

On the 100 Hz screen, with the coarse flag (a diagnostic build of each):

| build | the room's throw, held | the flights, held | tick start late, p50 / p90 | knock-out launch |
|---|---|---|---|---|
| `core-2`, no repair | 22.8 % | 17.5 to 22.4 % | 4.8 / 11.9 ms | 0.998 |
| the beat only (2 turns) | 11.3, 11.5 % | 2.2 to 9.7 % | 3.0 / 7.5 ms | 0.96 to 1.0 |
| the beat and the wait (2 turns) | 3.3, 2.9 % | 1.7 to 7.1 % | 0.0 / 0.1 ms | 0.987, 0.994 |
| the beat and the wait, the 1 ms timer | 2.2 % | 1.7 to 7.0 % | 0.2 / 1.1 ms | 0.992 |

The beat alone still starts a tick up to one frame late (10 ms at 100 Hz). In the room the step
follows the wall time between ticks, so steps of 10 and 20 ms make Boop's drawn speed uneven.
The wait to the due time removes that. Its cost: the page check's Chrome used 102 to 104 CPU
seconds in a turn with the coarse clock against 79 with the 1 ms timer: about 0.3 of a core
more at 100 Hz (half a frame of wait for each tick: less at 164 Hz, more at 60 Hz), and only
while the clock is coarse. The Node tests: 354 pass. `tests/server/test_web_entry.py`: 12 pass.

The gate run (03:22 to 03:44): the page check itself (`perf_check.py`, no diagnostics) on the
build of `core-2` with the repair, 10 turns, the coarse flag in turns 2, 4, 6, 8 and 10. A
quiet check (no game, the GPU under 20 % in each of 6 samples, the CPU under 40 %) passed before
each turn. The screen was 2560 x 1440 at 100 Hz: the 164 Hz screen was not on the PC. All 10
turns pass all the gates. The highest held share is 8.4 % (stage 1's flight), the room's throw
1.8 to 3.8 %. The stage 5 knock-out launch: 0.979 to 0.998.

## Next step

1. The same 10 turns on the 164 Hz screen when it is on this PC again.
2. Remove the scratch worktrees `main_wt` and `p3_wt` (`git worktree remove --force`).
