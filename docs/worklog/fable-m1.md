# Worklog: M1, the playable core (physics and systems)

The log of the physics and systems work of M1. Results and their tables are
in `docs/M1_RESULTS.md`. The M0 log (`fable-m0.md`) is closed.

Rules that stand: an attempt is one written hypothesis, one change, one
re-run. A failure is written as a failure, with its numbers. No gate is made
weaker. Every timed run goes through the quiet-GPU tools.

## The order (orchestrator, 2026-12-06)

A. The frame time in play, at the true pace of 60 Hz, and a keep-warm rule.
B. Attempt 4 on `sim_p99` (the last one).
C. `NedoBackend`, `GameEnergy` items 1, 3, 4, 5, 7, 7a and 9, the spring gate.
D. The measured speed cap.
E. The M1 gate.
F. After the gate: board issues 15 and 20, 10, 4 and 5, 16, and `docs/LAWS.md`.

Addition of 2026-12-06 22:35 (the owner's order, through the orchestrator):
the speed cap is a problem to solve, not a number to accept. Parity targets
for `NedoBackend`, with the stand-in as the floor: a bowling ball that hits
Boop at 32 m/s, a body speed of 19 m/s after it, a wall hit at that speed,
with no inverted element, no tunnelling and no energy gain, inside the
frame-time gate. If the plain solver fails a target, each written attempt is
one idea (more substeps only on impact frames, a swept contact for fast
props, an impulse that is spread over the next ticks, a speed-aware step).
The backend reports its true limits in `HELLO.limits`
(`prop_speed_max_mps`, `body_speed_max_mps`, `prop_mass_max_kg`), from
measured values only. Recovery targets of the presets (volume back to 0.97
of rest after a hard hit: Rubber 0.6 s or less, Jelly 1.2 s or less, Gummy
2.0 to 3.0 s): measure what Jelly and Gummy do today, report it, and do not
tune for it before the gate.

Second addition of 2026-12-06 (the owner's order, through the orchestrator),
item G, after the gate items and reported apart from the gate: the launch
mode "The Range". Boop flies and bounces along a long flat range at 20 to
40 m/s. A measured experiment: (1) the same free flight (same spin, same
deformation) at a mean speed of 0, 20 and 50 m/s, in the world frame and in
a frame that moves with the mean velocity: the difference of the deformation
over 2 s, the frame time, and where the world frame fails; (2) a landing at
30 m/s along the floor and 3, 6 and 10 m/s into it, with the friction of
the solver: no inverted element, no tunnelling, no energy gain, volume
back, the highest pair of speeds that passes and what breaks first; (3) if
a landing fails, written attempts, one idea each; (4) the measured numbers
in `HELLO.limits` (`body_speed_max_mps` for flight and for landing apart if
they differ). A clear negative result with numbers is a valid result.

## Decisions (mine, recorded so that the orchestrator can overrule them)

| # | Date | Decision | Reason |
|---|---|---|---|
| D1 | 2026-12-06 | The limit for GPU memory of other programs in a clean reading goes from 4300 to 6000 MiB (`physics/benchenv.py`). | With a slicer, a chat program and a browser open the desktop holds 4.2 to 4.7 GB at 7 to 8% load: memory that idle programs hold is not load. The old limit blocked timed runs on a quiet GPU. A game is found three ways: its load (over 35%), its memory (the game of M0 held 7.7 GB), and now its process (a GPU program from a game folder). The training guard uses the same 6000 MiB (the owner's decision). |
| D2 | 2026-12-06 | A timed job holds `runs/BENCH_ACTIVE` from its first moment, also while it waits for a quiet GPU. Work that measures no frame time may run beside the training: only a game makes it wait. | The training yields to the file and not to a wish. Before, the file was absent while a timed job waited, so the two could wait on each other. |
| D3 | 2026-12-06 | "The first hit after a 5 s rest" is read as: the slowest frame of the first wall hit of the first T3 run after the rest (13 frames from the first frame that costs 1.25 times a frame of free flight). The slowest frame of the whole first run is reported beside it. | The gate names the hit. One frame in 119 that another program delays is not the hit, and `sim_p99` of continuous play already bounds such frames. |
| D4 | 2026-12-06 | In M1 the backend uses `K_burst` only for the 15 substeps after a restore (section 12 item 3). It does not raise the iterations on impact frames. | T3 at `K_burst` costs more than 12 ms a frame (M0: Jelly 12.65 ms, Gummy 12.25 ms), so a burst on every impact breaks the frame gate. After a restore one slow frame is the smaller harm. |
| D5 | 2026-12-06 | The spring gate, as numbers (`scripts/m1_spring.py`, written before its first run): 1 s of loading, then a hold of 3 s. One-frame error: 24 states of the hold, every state within 3 mm RMS against `K_ref` (60, doubled until a doubling moves the result by less than 0.3 mm). "Kinetic energy does not grow": the largest value of the third second is at most 1.05 times the largest value of the second second, plus 0.5 mJ. `I_self` = 0 after every frame of the hold. No NaN, no step-size divergence. Frame gate: `sim_p99` of the 4 s at the pace of 60 Hz at most 12 ms. "The strongest value that passes": it passes in every case of its kind, and every weaker value of the ladder passes too. | Section 7 gives the gate in words. A hanging body swings, so the energy rule compares the peaks of two seconds and not two moments. |
| D6 | 2026-12-06 | The backend refuses a dynamic prop (`test_spawn` with a mass) in M1 and answers "locked". Kinematic props (the weight of T2) work. | A dynamic prop needs the rigid coupling of section 7, which is M2 work. A refusal is true. A prop that looks dynamic and is not would be false. |

## Log

### 2026-12-06, item A: the frame time in play

- New tool `scripts/m1_measure.py pace`: one rule at a time, never in turn
  with another rule (the fault of the M0 `paced` measurement that the review
  found). For each rule: 3 s with no GPU work, 5 s of rest at 60 Hz with a
  settled Boop, the test once ("the first run after the rest"), then the
  test again and again at 60 Hz until 600 timed frames exist.
- First reading with the clock log on (`nvidia-smi` once a second): frame
  spikes of 18 to 28 ms also in the back-to-back way. A reading of the GPU
  clock disturbs a frame. The clock log is off by default now. What it
  showed stays useful: at rest at 60 Hz with no rule the clock falls to
  about 1900 MHz (full: 2805 MHz), in continuous play it stays at 2805 MHz.
- Result with no rule (`explore_*_b`, `explore_jelly_T3_c`): continuous play
  passes 12 ms, but the first hit after the rest fails on Jelly (13.7 and
  14.4 ms in two runs), and T2 costs 32% more at the median than with a warm
  GPU (7.15 against 5.41 ms on Gummy). The review's finding is confirmed.
- Rules compared: steady GPU work in the loop for all the free time
  (`fill:1.0`), and the same from a thread of its own (`warm`,
  `physics/keepwarm.py`: the form that the server can use, because the
  server and not the backend owns the time between two frames). Both hold
  the full clock. `warm` is the rule of the game.
- A true pause (no frame at all for 5 s, as with no player connected) is
  another case: the first two frames after it cost 82 and 68 ms. A burst of
  the light keep-warm work before the first frame does not help (the frames
  then cost 14 to 28 ms for 13 frames): light work holds a clock that is
  up, and it does not bring a clock up. See the results document for what
  the backend does after a pause.
- The gate of item A on the collider-mesh path (the M0 scenes, rule `warm`,
  three clean runs each, files `runs/m1/gate_*`): Gummy T2 and T3 and Jelly
  T2 pass. Jelly T3: `sim_p99` 10.15, 9.80, 9.90 ms (pass), the first hit
  after the rest 11.86, 10.60, 12.08 ms. FAIL by 0.08 ms in one run of
  three. This is attempt 1 on item A (the keep-warm thread).

### 2026-12-06, the game path (items C and E)

- `make_sim(scene, settings)` gives `GameSim` for a scene with
  `meta["analytic"]`: the room is six planes in the energy, and each other
  box collider is a kinematic box (the plate of T2 follows its script at
  every substep). `proxy_scene(..., analytic=True)` builds such a scene.
  `tests/physics/test_game_scenes.py` compares the two paths (4 tests pass:
  the drop comes to the same height within 4 mm, the squash carries the
  same load within 15%).
- The gate of item A on the game path (`runs/m1/game_*`, rule `warm`):

  | Preset | Test | `sim_p99`, each run, ms | First run after the rest, ms | Result |
  |---|---|---|---|---|
  | Gummy | T2 | 5.55, 6.40, 5.89 | 5.39, 6.57, 5.88 (p99) | pass |
  | Gummy | T3 | 8.27, 7.51 (run 2 was not clean) | 8.22, 9.52 (first hit) | 2 clean runs of 3: owed |
  | Jelly | T2 | 5.59, 5.74, 6.56 | 5.62, 5.58, 6.17 (p99) | pass |
  | Jelly | T3 | 9.61, 8.82, 9.64 | 9.73, 9.11, 12.33 (first hit) | FAIL by 0.33 ms in run 3 |

  The game path is cheaper than the collider meshes (Jelly T3 median 5.5
  against 6.1 ms). The failed run: every frame of its first run is slower
  (flight 5.6 to 6.1 ms against 4.7 to 4.8 ms in the other runs), and two
  frames of 12.3 and 11.5 ms are at places where the play median is 6.0 ms.
  The run before it was marked not clean. So the likely cause is GPU work
  of another program during the run, which the reading before the run did
  not see. This is not proven, so the result stays a failure. Two things
  follow: the tool takes a load reading after the first run too (a run with
  outside load in it does not count, for a pass as for a failure), and item
  B is the real fix, because it makes the wall-hit frames cheaper.
- Also seen: single frames over 12 ms in continuous play (Jelly T3 run 1:
  3 of 714, the slowest 14.07 ms; Jelly T2 run 3: 2 of 656, 15.16 ms).
  `sim_p99` passes. They are in the report as they are.
- `server/nedo_backend.py` runs: 9 tests in `tests/server/test_nedo_backend.py`
  (hello and progress, grab and throw, anchor and cancel, pin, live preset
  change, kinematic weight, gravity and slow motion, restore, refused
  commands).

### 2026-12-06, late: tools for items B to G, and a game on the GPU

- At about 23:21 local time the owner started a game. Every GPU job of
  mine yields. The detached job `m1-queue-1` waits for the GPU and then
  runs, one after the other: the spring ladders (grab and pin, both
  presets), the refresh costs (item B), the owed run of the item A table,
  `m1gate` three times, and the speed ladder `m1speed` once. A step that
  a game stops starts again by itself: its work is saved.
- Written while the GPU was not free (not run yet, unless said):
  - `scripts/m1_spring.py` (the spring gate, decision D5). One trial ran:
    Gummy, grab, 3000 N/m: one-frame error 0.38 mm (head) and 0.43 mm
    (hand) against 3 mm, `I_self` 0, no inverted tet, 49 N of load (Boop
    has a mass of 5.0 kg), stretch 17 mm. The energy rule failed on the
    head case (the peak of the kinetic energy went from 6.10 to 7.23 mJ
    from the second to the third second) and passed on the hand case
    (514 to 128 mJ). The ladder shows if this is the spring or the rule:
    a rule that fails the weakest spring too is a wrong rule, and I say
    so before I change it.
  - `scripts/m1_refresh.py` (item B: the GPU cost of each stage of one
    self-contact refresh, each stage captured alone and replayed).
  - `scripts/m1_range.py` (`flight`, `landing`: item G; `prop`: the
    bowling ball of the parity target, as a kinematic ball, which is the
    hardest case; `recovery`: volume and shape after one hard hit).
  - The grids `m1speed` and `m1speedtimes` (T3 at 8.5 to 30 m/s) and
    `m1rooms` and `m1roomtimes` (T3 in the smallest and the tallest room
    of the preview). `throw_scene(..., room=...)`.
  - A new check on T3 in `physics/bench.py`: "no energy gain" (kinetic
    energy plus height energy stays within 1.01 times its start value,
    read after every substep; `Sim.mechanical_energy`).
  - `tests/server/e2e_nedo.py`: the browser E2E of the M1 gate against
    `NedoBackend` (grab, throw, pin, preset change, latency and frame
    time), with the record of `/healthz` during the start and a cold
    start (empty kernel caches) for the compile time.
- Board issue 2: answered (the room is a parameter of `NedoBackend`; what
  to check again in another room). `NedoBackend` now starts Boop at the
  middle of the floor of the room of the session.
- A fact for item B, from the code: the hash grid of the refresh is a
  table of 64^3 cells that wraps. With a cell of about 35 mm, Boop (0.40 m
  high) fills about 600 of the 262,144 cells. Each refresh clears the
  table and takes a prefix sum over it, two times (triangles and edges).
  A wall-hit frame costs about 4.7 ms more than a frame of flight for
  about 16 refreshes, so one refresh costs about 0.29 ms. The measurement
  says which stage holds that time.


### 2026-12-07, about 08:00 to 08:40 UTC: queue results, the flag rule, the hypothesis of attempt 4

**The queue ran after the game ended.** Spring ladders (untimed, 11 values
from 500 to 80,000 N/m, two cases each; `runs/m1/spring_*.json`): every row
has a one-frame error of 0.08 to 0.47 mm (limit 3 mm), `I_self` 0. Grab on
Jelly, pin on Gummy, pin on Jelly: every value passes. Grab on Gummy: the
head case fails the kinetic-energy rule at 3,000 (3.22 to 9.68 mJ), 8,000
(2.85 to 4.19 mJ) and 12,000 N/m (1.07 to 1.82 mJ), and passes at 5,000
and at 20,000 to 80,000. By rule D5 as written the strongest value is
2,000 N/m. The failures are not ordered by the stiffness and are at the
level of 1 to 10 mJ: this is the rule, not the spring. I do not change the
rule before I have read the energy series (owed). Pin on Jelly, case
`hands`: 1 inverted tet during the hold at 3,000, 5,000, 12,000 and 80,000
(reported, not a gate in D5).

**The flag rule (order of the orchestrator, 00:30 local).** The queue
waited for a host CPU load under 50% and held `runs/BENCH_ACTIVE` all that
time, so the night training waited too, with an idle GPU. The load comes
from CPU-only sessions of the project and continues for hours. Change, in
`physics/benchenv.py` (`wait_until_clean(flag=...)`, `flag_wanted`): a
waiting timed job does not hold the flag while the host CPU is the only
reason for the wait (GPU load beside a loud CPU counts as the trainer's
while `TRAIN_ACTIVE` is fresh). When the CPU is quiet it takes the flag,
and the wait ends only after the flag was held for 20 s (the trainer polls
every 15 s) and three readings in a row were clean, each with a new CPU
reading. A game or GPU load of another program keeps the flag as before.
The 50% rule is unchanged. Also: work that measures no frame time no
longer waits for the host CPU. Five new tests (20 pass). Queue 2
(`.local/fable/m1_queue_2.sh`) runs the untimed steps first (`m1gate` three
times, `m1speed`), then the timed ones.

**Item B: what the measurement says** (`runs/m1/refresh_jelly.json`, T3
frame 15, the first wall hit, clean GPU; each stage captured alone, so each
figure holds about 6 us for the start of a graph):

| Stage of one refresh | Triangles (3,052), us | Edges (4,578), us |
|---|---|---|
| clear the table of 64^3 | 27.4 | 6.0 |
| centres and extent | 5.2 | 33.2 |
| keys and histogram | 5.8 | 6.2 |
| prefix sum over 262,144 counters | 8.7 | 15.5 |
| stable sort of the keys | 20.0 | **74.5** |
| pack the primitives | 7.5 | 7.0 |
| narrow phase | 11.5 | 22.2 |
| row sums | 11.0 | 11.0 |

One refresh as a whole: 148 us (both grid queries 130, the choice of the
surface 10, the pack of the pairs 9). The table of 32^3 saves about 30 us
(clear and prefix sum), which is 20% of a refresh: my candidate of M0 is
the smaller part. The larger part is the sort of the edge keys: torch
sorts up to 4,096 keys with a fast method and more keys with a slower one,
and Boop has 4,578 edges. The build of the grid (clear, prefix sum, sort)
is about two thirds of a refresh, the narrow phase one quarter.

The Gummy reading (387 us, a "saving" of -29 us) is not valid: the host CPU
was at 74 to 99% right after it, and single stages jump by 80 us against
the Jelly reading. It is not used.

A second fact, from the code (`nedo/solver/graph.py`, `prepare`): the
refreshes of a wall hit come from the predictor walk. Each substep walks
from the old positions to the inertial target in steps of at most
`gamma * r_q / 2` = 8.5 mm for each vertex, and each step that reaches that
bound refreshes. A vertex with 8.5 m/s in the frame needs 28 mm a substep:
3.3 refreshes. That is the measured 3.24. The count is set by the speed of
the deformation, so no cheaper frame rule removes it (attempt 2). What is
left is the price of one refresh. In the live graph one more refresh costs
0.28 to 0.30 ms of frame time (wall hit 9.37 ms with 16.2 refreshes,
flight 6.27 ms with 6.5, dense contact 4.59 ms with 0.2), which is twice
the isolated figure: a refresh also brings one more predictor step with
its truncation, and the conditional nodes of the graph.

**Hypothesis of attempt 4 on `sim_p99` (the last one), written before the
change.** The wall-hit frames pay for the grid build of each refresh. A
grid build with a table of 32^3 cells and a counting-sort scatter (one
kernel that puts each primitive in its cell range) in place of the stable
sort makes one refresh cost at most 75 us in the isolated measure (from
148 us), and it lowers the frames of the first wall hit of T3 by at least
1.0 ms (16 refreshes times 73 us = 1.2 ms expected) and `sim_p99` of T3 by
at least 0.8 ms. The pair lists are the same sets: the grid wraps at any
table size and the narrow phase is exact, and no row limit is set, so only
the order of the pairs in a row changes. One change: the function
`_build_grid` of `nedo/collision/hash.py` with its two kernel constants
(table size, scatter), off by default (upstream), on in `SimSettings`. One
re-run: `scripts/m1_refresh.py` for the price of a refresh, then the timed
T3 runs. If `sim_p99` falls as said: Rubber (K 15, damping 1 /s) on the M0
proxies in three runs, and Gummy K 10 with no damping. If it does not:
that is the failure of attempt 4, the fallback of the ruling stands
(Rubber stays out, the damping stays).

### 2026-12-07, 08:45 to 09:00 UTC: attempt 4, the change and its first readings (untimed)

- The change is in: `nedo/collision/hash_kernels.py` (the table side as the
  kernel constant `L`, the new kernel `grid_scatter`), `nedo/collision/hash.py`
  (`_build_grid(log_side, scatter)`; a query reads `grid_log_side` and
  `grid_scatter` from its detector), `physics/sim.py` (`SimSettings.grid_side`,
  `grid_sort`; defaults 64 and "stable", the build of the release). Both
  settings are in `bench.NOT_PHYSICS`: a reference is shared between the
  builds. `PATCHES.md` and `scripts/verify_vendor.py` hold the two files
  (54 upstream files, 6 patched, clean).
- `tests/physics/test_grid_build.py` (GPU, 4 pass): a folded ball, at the
  origin and 40 m away from it, gives the same sets of pairs with (64,
  stable), (32, stable), (64, scatter), (32, scatter), (16, scatter) and
  (8, scatter). A throw at a wall with (32, scatter) ends within 1 cm of the
  throw with the build of the release.
- One fact that the summary of a detection shows: the largest row of the
  edges is not the same number with the scatter (79 with the stable sort,
  89 to 96 with the scatter, totals equal). A pair of edges is kept in the
  row of the edge that comes first in the cell order. The row capacity is
  512, and the reserve is taken from a pass with the same build.
- First reading of the builds side by side (`scripts/m1_refresh.py --untimed`,
  Jelly, T3 frame 15, one whole detection in a graph of its own, three
  rounds in turns). It ran beside the training, so the absolute times do
  not count; the ratios are the information:

  | Build | One detection, us (median of 3) |
  |---|---|
  | 64, stable (release) | 365 |
  | 32, stable | 339 |
  | 64, scatter | 187 |
  | 32, scatter | 176 |
  | 16, scatter | 178 |

  The scatter halves a detection. The table size gives 3 to 7%. The clean
  reading is queued (`refresh_builds_<preset>`), then the timed sweeps
  `m1btimes` (M0 proxies, both builds side by side, the two valid presets,
  Gummy with no damping, Rubber) and `m1bgametimes` (the solver of the
  game), three times each, and the gates with the new build (`m1b`,
  `m1bgame`, untimed).
- `m1gate1` (untimed, the M0 settings on the solver of the game, every gate
  but the frame time): 6 of 6 valid.
- Grab on Gummy, the head case again with a hold of 10 s
  (`runs/m1/spring_long_gummy.json`), largest kinetic energy of each second
  of the hold, mJ: 2,000 N/m: 108, 15.5, 3.7, 7.9, 7.2, 5.7, 3.5, 1.2, 4.1,
  1.6. 3,000 N/m: 47.7, 7.7, 6.1, 8.3, 8.1, 8.8, 5.3, 8.8, 12.0, 13.0.
  20,000 N/m: 6.5, 0.9, 0.9, 0.8, 1.4, 0.9, 1.4, 1.0, 1.3, 0.9. 80,000 N/m:
  6.0, 0.5, 0.7, 0.4, 0.6, 0.6, 1.2, 1.1, 0.6, 1.1. All four pass the rule
  of D5 in this run (seconds 2 and 3), also 3,000, which failed in the
  ladder: the rule reads a noise of the weak springs, and its verdict at
  one value changes from run to run. What the long hold shows: with a weak
  spring (2,000 and 3,000 N/m) the body keeps a motion of 4 to 13 mJ
  (5 kg at 4 to 7 cm/s, a bounce of about 2 mm on the spring) that does
  not die in 10 s, and at 3,000 N/m it is larger in the last two seconds
  than before. With 20,000 and 80,000 N/m the energy stays at about 1 mJ.
  So the stiff springs are the stable ones, and the weak ones are the
  doubt. This fits "the strongest value that passes" of the order.
- The tools that share the GPU: work that measures no frame time now
  yields to a fresh `BENCH_ACTIVE` (a timed benchmark comes first), and it
  writes `runs/PHYSICS_ACTIVE` while it runs, so that a waiting timed job
  does not take its GPU load for the load of another program (one row in
  the table of `docs/AGENTS.md`, a shared file). 22 tests pass.

### 2026-12-07, 09:00 UTC: `m1gate` three times, first runs of the range tool, the hard room

- **`m1gate1` to `m1gate3`** (untimed; the M0 settings on the solver of the
  game, T1, T2 with the kinematic plate, T3; every gate of section 11 but
  the frame time): 18 of 18 runs valid. One thing to say with it: the T3 of
  one preset has 4 to 6 inverted tets for 9 substeps at the first wall hit
  (frame 14) in each of the three runs. "No inverted tets" is a check of
  the M0 tool, not a gate of section 11, so the runs are valid. The parity
  target of 2026-12-06 asks for "no inverted element": by that word the
  throw of T3 at 8.5 m/s does not pass for that preset. The speed ladder
  (`m1speed`) gives the table.
- **First runs of `scripts/m1_range.py`** (Jelly, untimed, one run each;
  files `runs/m1/range_smoke_*.json`):
  - Free flight, 2 s, no gravity, squash 0.8, spin 6 rad/s, against the run
    at 0 m/s in the world frame. Moving frame: shape difference at most
    0.44 mm at 0 m/s, 5.7 mm at 20 m/s and 5.7 mm at 50 m/s, every check
    passes. World frame: inverted tets at frame 9 at 20 m/s and at frame 0
    at 50 m/s, shape difference 0.74 m and 0.53 m. So the moving frame
    carries a flight of 50 m/s, and the world frame does not carry 20 m/s.
  - A wall hit straight on at 8.5 m/s, one hand first, no gravity: fails
    hard. Inverted tets from the first substep of the hit (5,919 at the
    worst), depth 59 mm (limit 5), energy gain, volume down to 0.09 of
    rest. T3 at the same speed passes its gates. The differences: T3 puts
    0.80 of the speed into the wall (6.8 m/s), and it does not hit with a
    hand first.
  - A landing, feet first, 10 m/s along the floor and 3 m/s into it:
    1 inverted tet at the touch, depth 10 mm, `I_self` up to 5.
  - A kinematic ball of 21.8 cm through Boop at 8.5 m/s, from the side (a
    hand first): depth 98 mm, 4,085 inverted tets.
- **What these runs say about the speed limit.** Two causes, apart:
  1. The room is a penalty of 10,000 N/m for each vertex. A small part of
     the surface (a hand, the feet) that arrives first has too few
     vertices to stop the body: to stop 5 kg from 3 m/s inside 5 mm needs
     about 90 vertices in contact. So a thin limb goes through the plane,
     and the penalty then throws it back with a force that the hit did not
     have (the energy gain).
  2. The speed of a pressure wave in the preset. With E and a Poisson
     ratio of 0.4, c = sqrt(2.14 E / density): 7.3 m/s for Jelly, 13.1 m/s
     for Gummy, 20.7 m/s for Rubber. A wall hit above that speed crushes
     the first layer before the rest of the body knows of the wall: the
     volume falls to a tenth. The oblique throw of T3 has 6.8 m/s into the
     wall, just under the 7.3 m/s of Jelly. This sets how fast a body of a
     preset can hit a wall with no inverted element, whatever the solver
     does. A higher Poisson ratio raises this speed with no change of the
     softness in shear (0.47: 1.6 times, 0.49: 2.8 times), at a cost in
     iterations that is not measured.
- **Attempt 1 on the speed (items D and G), hypothesis written before the
  run:** cause 1 goes away when the planes of the room are hard. Change:
  `SimSettings.hard_room` (the solver of the game only). Every target of a
  vertex (the inertial position, the predictor target, each proposal of
  the optimizer) is put inside the room before the DAT truncation
  (`GameEnergy.clamp_to_room`, through the solver's own hook for pins,
  `Solver.constrain`: no vendor change). The room is convex, so the
  truncated step ends inside: the depth is zero at any speed, by
  construction, and DAT keeps its guarantee. The penalty stays for the
  last 2 mm and for the friction. Expected: depth 0 in the straight wall
  hit and in the landing, no energy gain, far fewer inverted tets in the
  landing at 3 m/s into the floor; the crush of the straight wall hit at
  8.5 m/s on Jelly stays (cause 2). Runs: `recovery --head-on` and
  `landing`, each with and without `--set hard_room=true`, both presets
  (job `m1-dev-d`, after the speed ladder). New GPU test:
  `test_hard_room_keeps_every_vertex_inside`.
- The range tool now takes `--set` (settings of an attempt), `recovery`
  uses the direction of T3 by default (`--head-on` for the straight hit),
  and the kinematic ball comes from the front at the chest (a throw at
  Boop), with speeds from 2 m/s.

## 2026-12-07, later: queue 5 stopped at a step boundary (the thread changes account)

The orchestrator ordered: let the running timed queue end, start nothing
new, write the state, end with nothing in the background.

- Queue 5 (`m1-queue-5`) was held with `.local/fable/GPU_HOLD` at 10:45 UTC
  and stopped at 10:48 UTC, after the timed step that ran had ended. No
  timed run was cut. `runs/BENCH_ACTIVE` and `runs/PHYSICS_ACTIVE` are
  gone. `GPU_HOLD` is still there: remove it when a new queue starts.
- **Done by queue 5 (timed, clean readings):**
  - `runs/m1/refresh_builds_jelly.json`, `refresh_builds_gummy.json`: one
    detection, median of 5 rounds, us. Jelly: 180 (64 stable), 167
    (32 stable), 114 (64 scatter), 110 (32 scatter), 106 (16 scatter).
    Gummy: 144, 129, 78, 74, 73. The scatter gives the gain. The table
    size gives 4 to 5 us.
  - `m1btimes1` (24 rows; release against 32^3 with the scatter; `sim_p99`
    in ms, limit 10). Jelly T1/T2/T3: 6.44/7.06/**10.36** against
    6.10/7.54/9.28. Gummy with damping: 6.51/7.68/9.47 against
    6.24/9.13/9.07. Gummy with no damping: 6.68/7.94/9.86 against
    6.16/7.70/9.08. Rubber K 15: 8.49/9.35/**10.31** against
    8.20/9.47/**11.01**. So in run 1 Rubber fails with both builds, and
    the release build of Jelly fails T3 too. One run does not decide.
  - `game_gummy_T3_r2` (item A, the game path): `sim_p99` 8.48 ms, first
    hit 9.14 ms, clean. The Gummy T3 row of the game path is now 3 of 3
    and passes. Item A still fails on the first hit of Jelly T3 only
    (12.08 ms and 12.33 ms, one run of three on each path).
- **Not run by queue 5 (owed, in this order in `.local/fable/m1_queue_5.sh`;
  a done step is skipped at a restart):** `m1times1..3`, `m1btimes2..3`,
  `m1bgametimes1..3`, the pause burst, the spring `time` runs,
  `m1speedtimes`; untimed: the GPU tests of `test_game_scenes.py` and
  `test_grid_build.py`, the range runs with and without
  `--set hard_room=true`, the cap ladders at 80,000 N/m, `m1b1`,
  `m1bgame1`, `m1speed1` (Gummy) to `m1speed3`, `m1rooms`, `m1roomtimes`.
- **Not verified:** `test_hard_room_keeps_every_vertex_inside` has never
  run. The full host-only suite has not run since the settings change
  (only the two tests that failed were run again, and they pass). The
  E2E script `tests/server/e2e_nedo.py` has never run.
- **Decisions that wait for runs 2 and 3:** the verdict of attempt 4
  (keep the new build as the game's setting, Rubber, Gummy with no
  damping). If it is kept, the gate of item A runs again with
  `grid_side=32, grid_sort="scatter"` under a new prefix.
- **How to go on:** `rm .local/fable/GPU_HOLD`, then
  `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_detached.ps1 -Name m1-queue-6 -Command "bash .local/fable/m1_queue_5.sh"`
  (a new job name; the log is `runs/jobs/<name>/log.txt`).

## 2026-12-07, 10:50 UTC: the thread runs on the other account; queue 6; the guards of the WebGPU port

- Queue 6 (`m1-queue-6`, `.local/fable/m1_queue_6.sh`) runs the owed timed
  steps only: `m1times1..3`, `m1btimes2..3`, `m1bgametimes1..3`. The untimed
  part of queue 5 does not start again as it was: the orchestrator ordered
  the guards of the WebGPU port first, and the wall hit with the load on
  each body part before the landing and the flight.
- **What the WebGPU port did** (commit `bcb66c0`, branch `webgpu-range`,
  `docs/worklog/neon-webgpu.md`, "Step 9"): zero inverted tets and zero
  depth in 27,331 states, wall hits at 10 m/s included. Its guards, and
  what I took:

  | Guard of the port | In the game's solver | Where |
  |---|---|---|
  | Room-DAT: the step of a vertex is clamped at each plane, component by component, in the first DAT kernel. The inertial position stays free. | Taken. It replaces the mechanism of attempt 1, which had not run: that one clamped the inertial position too, and the body would then lose the push of its own inertia on the wall. | `physics/game_dat.py`, `SimSettings.hard_room` |
  | Tet-DAT: the 7 splits of each tet (4 vertex against face, 3 edge against edge) are DAT pairs, with a least distance of 2e-5 m. | Taken, as a kernel of its own after the surface pairs. | `physics/game_dat.py`, `SimSettings.tet_dat` |
  | Plane guard on the moving frame, with the extreme velocities, in every chunk. | Taken in another form. My frame is chosen once in a rendered frame on the host. Toward a plane that the body can reach before the next choice, the frame moves at most at 0.5 x the formula `v_max`. A vertex that the frame carries past a plane has the plane as its target (the port leaves it outside until it moves in by itself). | `GameSim._guard_frame` |
  | Plane guard on the rigid pre-move. | Not taken: the game's solver has no rigid pre-move. | - |
  | The XPBD pass after a substep, off. | Not taken: the game's solver never had one. | - |
  | Predictor rounds go on while a round made progress. | Not taken yet. The release stops the predictor when a round asks for no refresh. | - |

  No vendored file changes: `GameDAT` takes the place of `solver.dat`.
- **A new setting changes no key of an old result.** `SimSettings.keyed()`
  leaves a setting of `LATE_SETTINGS` out when it has its default, and the
  keys of `physics/bench.py` use it. Checked: the keys of `m1times` and
  `m1btimes` name the files that were on disk before the change. (Adding
  `hard_room` this morning did change every key: `m1gate1` has the old
  ones.)
- **Attempt 1 on the speed (cause 1), the hypothesis as it stands now,
  before any run:** with `hard_room` the depth is at most 0.02 mm in the
  straight wall hit of Jelly at 8.5 m/s (59 mm without), with no energy
  gain. Inverted tets stay (cause 2).
- **Attempt 2 on the speed (cause 2), hypothesis before the run:** with
  `hard_room` and `tet_dat` the same hit has no inverted tet at any substep
  (5,919 without), the volume stays above 0.5 of rest (0.09 without),
  `I_self` stays 0, and the body comes back from the wall. The price is
  frame time: one more kernel over 12,660 tets in each of about 18
  truncations of a substep. I expect 0.5 to 2 ms a frame in a hit and
  nearly nothing in free flight (most splits end at the first test). If
  the hit has no inverted tet but the body sticks to the wall or the frame
  time of T3 passes 10 ms, the attempt fails on that count and I say so.
  Runs: job `m1-dev-e` (`.local/fable/dev_e.sh`): the two GPU tests
  (`test_hard_room_keeps_every_vertex_inside`, `test_tet_dat_keeps_every_tet`),
  then the straight hit three ways (no guard, room, room and tets).
- **The load on each body part** (`PartLoads` in `scripts/m1_range.py`):
  the rate of change of the momentum of the part without its weight, from
  `tet_part` of the mesh file. `peak_n` over one substep, `peak_frame_n`
  as the mean over one rendered frame, `peak_g` against the weight of the
  part. `--lead hand|head|feet|front|back` turns the body for a straight
  hit. The tuck dive needs the pose rig of M3 and is not in these runs.
- The full host-only suite after these changes: 253 passed, 5 skipped
  (`python -m pytest tests/physics tests/server -m "not gpu"`).

### 2026-12-07, 11:10 UTC: attempts 1 and 2 on the speed, results (job `m1-dev-e`)

The straight wall hit, one hand first, Jelly, 8.5 m/s, no gravity
(`runs/m1/range_smoke_guard.json`; the formula `v_max` is 45.9 m/s, so the
frame limit of 0.5 x `v_max` never acted and the frame moved at the speed
of the body):

| Guards | Inverted tets (worst) | Least J | Depth, mm | `I_self` | Least volume | Energy, J (start 208) | Speed back, m/s |
|---|---|---|---|---|---|---|---|
| none | 6,192 | -83.6 | 62.0 | 13 | 0.10 | 208 | 2.6 |
| room | 764 | -1.65 | 7.09 | 0 | 0.50 | 208 | 3.2 |
| room and tets | 0 | 0.0013 | 37.5 | 0 | 0.71 | 11,741 | 60.9 |

GPU tests: `test_hard_room_keeps_every_vertex_inside` passes (a ball, T3 at
12 m/s). `test_tet_dat_keeps_every_tet` fails: no inverted tet (148 without
the guards), but a depth of 236 mm.

- **Attempt 1 (room): FAIL as written.** The depth fell from 62 to 7.09 mm,
  not to 0.02 mm. `I_self` and the volume are much better.
- **Attempt 2 (tets): the tet part of the hypothesis holds, the attempt
  fails on the rest.** No tet inverts at any substep and the least J is
  positive. But the depth is 37 mm and the body leaves the wall at 61 m/s
  with 56 times its energy.
- **The cause of both failures is the moving frame**, not the guards. The
  frame moved toward the wall at 8.5 m/s, so in each substep it carried the
  vertices at the wall 28 mm past the plane. My clamp gave those vertices
  the plane as a target. With the tets guarded, a vertex at the wall cannot
  move 28 mm against its neighbours in one substep (the tets between them
  are flat already), so the step is cut and the depth adds up. The targets
  then pull the carried vertices back by centimetres in one substep: that
  is a speed of tens of m/s that the hit never had. The WebGPU port has
  the two rules that prevent this, and I had weakened both: its frame does
  not move toward a plane at all when a vertex can reach it, and it never
  pulls a vertex that is outside back in (such a vertex only may not go
  further out).
- **Attempt 3 on the speed, hypothesis before the run:** with the frame
  rule and the clamp rule of the port as they are, the straight hit at
  8.5 m/s with both guards has a depth of at most 0.02 mm, no inverted tet,
  `I_self` 0, no energy gain (at most 1.01 x 208 J), and a speed back
  below the speed in. One change, the frame guard of the port in both its
  parts: (a) `GameSim._guard_frame` sets the frame velocity toward a plane
  to zero when the body can reach that plane before the frame is chosen
  again (gap of the nearest vertex under 1.25 x the period x the fastest
  approach, plus 10 mm); (b) the first DAT kernel clamps the step of a
  vertex that is inside at the plane, and a vertex that is outside may
  only not move further out. The price to measure: with the frame at rest
  toward the wall, the last frame before a hit pays DAT refreshes for the
  rigid motion. Runs: job `m1-dev-f` (the two GPU tests, the test now also
  checks the energy; the straight hit three ways under the name
  `range_smoke_guard3`).

### 2026-12-07, 11:10 UTC: attempt 3 on the speed passes (job `m1-dev-f`)

The same straight hit (Jelly, 8.5 m/s, one hand first), with the frame
guard of the port (`runs/m1/range_smoke_guard3.json`):

| Guards | Inverted tets (worst) | Least J | Depth, mm | `I_self` | Least volume | Energy, J (start 208) | Speed back, m/s | Shape back, s |
|---|---|---|---|---|---|---|---|---|
| room | 488 | -0.96 | 0.000 | 0 | 0.56 | 208 | 3.1 | 1.68 |
| room and tets | 0 | 0.0009 | 0.000 | 0 | 0.57 | 208 | 2.9 | 1.65 |

- **Attempt 3: PASS.** Every check of the range tool passes with both
  guards: no inverted tet at any substep, depth zero, `I_self` 0, no
  energy gain, and the body comes back at 2.9 m/s.
- The two GPU tests pass (`test_hard_room_keeps_every_vertex_inside`,
  `test_tet_dat_keeps_every_tet`: a ball at 16 m/s, 148 inverted tets
  without the guards, none with them, depth under 0.02 mm, kinetic energy
  never above 1.05 times the start).
- First loads on the parts (the same hit, both guards; mean over one
  rendered frame, N, and against the weight of the part): head 1,077
  (50 g), torso 655 (47 g), pelvis 262 (45 g), left arm 180 (48 g), right
  arm 234 (63 g), legs 227 (59 g), whole body 2,289 (40 g).
- **The sharing rule of untimed work changed** (`physics/benchenv.py`,
  with tests): the clothes proof of another session writes no flag, and my
  untimed tools waited for its GPU load. Untimed work now waits only for a
  game and for a timed benchmark. A timed job waits as before.
- **Timed runs are blocked.** `scripts/clothes_proof.py` does not read
  `runs/BENCH_ACTIVE`. `m1times1` got 3 clean readings of 6, then the
  clothes job started under my fresh flag and the sweep waited. I stopped
  queue 6 at 11:04 UTC (no timed run cut, the flag removed) and told the
  orchestrator. Owed timed steps, as before: `m1times1` (the rest) to
  `m1times3`, `m1btimes2..3`, `m1bgametimes1..3`, and the new
  `m1guardtimes` three times.
- **Queue 7** (`m1-queue-7`, `.local/fable/m1_queue_7.sh`, untimed,
  resumable): the GPU tests; the price of the guards side by side
  (`scripts/m1_guard_cost.py`, untimed, T3 on both presets, T1 and T2 on
  Jelly); the wall hits with the part loads (five lead parts, 4 to 40 m/s,
  both presets, files `runs/m1/range_wall_<preset>.json`); the gates with
  the guards (`m1guard`); the speed ladder with the guards (`m1guardspeed`,
  8.5 to 40 m/s); the landing, the flight and the ball with the guards;
  then runs 2 and 3 of the two sweeps and the cap ladders.
  Restart: the same job under a new name; done steps are skipped.

### 2026-12-07, 11:30 UTC: what the guards cost, first readings and a profile

Untimed, side by side in one process, three rounds in turns, beside the
clothes job of another session (GPU load 44%): the absolute times are not
gate readings (`scripts/m1_guard_cost.py`, `runs/m1/guard_cost_*.json`).
Frame time in ms, mean / p99 / mean of the 10 slowest frames:

| Variant | Jelly T3 | Gummy T3 | Jelly T1 |
|---|---|---|---|
| no guard | 6.17 / 11.12 / 10.22 | 5.54 / 11.18 / 9.30 | 7.07 / 13.94 / 12.89 |
| room | 6.22 / 12.02 / 10.66 | 5.79 / 11.74 / 9.49 | 8.60 / 15.00 / 13.86 |
| room and tets | 7.05 / 16.37 / 13.26 | 6.32 / 11.73 / 10.98 | 9.00 / 16.61 / 15.24 |
| room and tets, grid build 32 with scatter | 6.65 / 14.20 / 12.30 | 6.17 / 10.82 / 10.06 | 8.41 / 14.65 / 14.23 |

So the guards as first written cost about 0.9 ms in the mean and 3 to 5 ms
in the slowest frames of Jelly T3. That does not fit the limit of 12 ms.

The profile (`.local/fable/guard_profile.py`, counters in `GameDAT`
behind `profile`; Jelly T3, counts are exact, times are not clean):

| Frame | No guard: projections / refresh requests / cut vertices in a projection | Room | Room and tets |
|---|---|---|---|
| 11 (flight) | 55 / 0 / 0 | 55 / 0 / 0 | 55 / 0 / 0 |
| 12 (the frame before the hit) | 55 / 0 / 0 | 63 / 10 / 75 | 65 / 12 / 326 |
| 13 (first hit) | 67 / 27 / 52 | 72 / 31 / 234 | 79 / 40 / 616 |
| 14 | 65 / 24 / 81 | 73 / 31 / 179 | 76 / 33 / 409 |
| 15 | 65 / 20 / 41 | 72 / 22 / 114 | 73 / 24 / 298 |

One projection alone at the last state costs 87 to 154 us without the tet
kernel and 30 to 76 us more with it (not clean).

Three costs, apart:

1. **The tet kernel itself.** About 11 us in a calm projection and about
   three times that in a hit. In a hit most splits fail the first test and
   then run the search for the widest gap (closest point, then up to six
   more axes).
2. **The frame stops one rendered frame too early.** The frame is chosen
   once in a rendered frame, so the rule stops it up to five substeps
   before the first vertex is at the wall (frame 12). The body then flies
   in a frame at rest: every projection reaches the DAT radius, asks for a
   refresh, and the tet guard cuts 326 vertices in each projection (a tet
   may move only a part of its own height in one projection, also when
   the whole body moves alike).
3. **More refreshes in the hit** (40 against 27): with the frame at rest
   toward the wall the back of the body moves at the full speed in the
   frame. This one is the price of zero depth and stays.

**Attempt 1 on the frame time of the guards, hypothesis before the
change:** two changes of the same guard code bring the price of both
guards on the slowest frames of Jelly T3 (mean of the 10 slowest, side by
side, untimed) from +3.0 ms to at most +1.5 ms, and the mean from +0.88 ms
to at most +0.6 ms, with the same physics (the straight hit at 8.5 m/s: no
inverted tet, depth 0, no energy gain, speed back within 10% of 2.9 m/s).
(a) A split of a tet clips with its first axis (the normal of the face, or
the common normal of the two edges) when that axis separates with a gap
above 2 eps. It is a valid dividing plane. The search for the widest gap
runs only when the first axis fails. (b) The frame stops at the substep
where the nearest vertex is one carry from the plane, not at the start of
the rendered frame: `GameSim` plans the stop when it chooses the frame and
applies it between two substeps. The plan depends only on the state at the
choice, so `step(5)` and five `step(1)` still run the same dynamics.

### 2026-12-07, 11:20 to 11:30 UTC: attempt 1 on the frame time of the guards, result (jobs `m1-dev-g`, `m1-dev-h`)

Both changes are in. The physics holds: the straight hit at 8.5 m/s with
both guards has no inverted tet, depth 0, no energy gain, speed back
2.86 m/s (2.9 before). `tests/physics/test_game_scenes.py`: all pass.

The first reading beside the clothes job (GPU at 77%) was useless: the
"guard" row and the "guard, grid build 32" row differ by 3.7 ms on the
slowest frames, and only the grid build is different. So the tool
`scripts/m1_guard_cost.py` has a new option `--quiet`: it holds
`runs/BENCH_ACTIVE` and waits for a quiet GPU, as a timed sweep does.

Jelly T3, quiet GPU, 5 rounds in turns, difference to "no guard" (mean /
median / p99 / mean of the 10 slowest, ms; `runs/m1/guard_cost5q_jelly_T3.json`):

| Variant | Absolute | Price |
|---|---|---|
| no guard | 5.66 / 5.45 / 9.39 / 8.50 | |
| room | 5.80 / 5.67 / 9.45 / 8.36 | +0.13 / +0.22 / +0.06 / -0.13 |
| room and tets | 6.44 / 6.21 / 11.84 / 10.13 | +0.78 / +0.75 / +2.45 / +1.63 |
| room and tets, grid build 32 with scatter | 6.13 / 5.86 / 10.80 / 9.31 | +0.47 / +0.41 / +1.41 / +0.81 |

**Verdict: FAIL by the numbers** (+1.63 ms against at most +1.5 ms on the
slowest frames, +0.78 ms against at most +0.6 ms on the mean). The base
of the hypothesis was a reading on a shared GPU, so the two are not a
clean pair. The changes stay: the room guard is now free on the slowest
frames, and the projections of a hit frame fall from 79 to 67 (the frame
no more stops a rendered frame early).

What the quiet reading shows: the price of the tet guard is the same on
the median frame (+0.75 ms) as on the mean. The median frame is flight.
So the cost is the kernel itself in each of the 55 projections of a
frame (about 14 us each), where it cuts nothing.

A new test, `test_frame_stop_is_the_same_for_any_batch`: `step(5)` and
five `step(1)` stop the frame at the same substep. It compares up to the
first frame with a stop. After the first contact two runs of the same
case differ in the fourth digit (the order of the atomic sums on the
GPU), and the substep of a later stop can change with that.

The range tool reports the crush of `docs/RANGE.md`, section 6, for each
part: the elastic energy for each kilogram, as the largest mean over 50 ms
(`GameSim.tet_energies`, `PartLoads`). First reading, Jelly, head first at
8.5 m/s: head 16.1, torso 13.9, pelvis 9.2, arms 3.6, legs 2.4 to 3.6 J/kg.

**Attempt 2 on the frame time of the guards, hypothesis before the
change:** a pre-test at the start of the tet kernel brings the price of
both guards on the median frame of Jelly T3 (quiet GPU, side by side, 5
rounds) from +0.75 ms to at most +0.40 ms, and on the mean of the 10
slowest frames from +1.63 ms to at most +1.3 ms, with the same physics
(the straight hit at 8.5 m/s: no inverted tet, depth 0, no energy gain,
speed back within 10% of 2.9 m/s). The pre-test: a tet whose four
vertices each move less than the radius of its inscribed sphere cannot
turn or go flat, whatever fraction each vertex gets (the width of a tet is
at least two radii). The kernel takes a lower bound of the radius,
sqrt(3) V / L^2 with L the longest edge, less 2 eps. It costs one triple
product and six edge lengths. A tet that passes skips its 7 splits.

### 2026-12-07, 11:30 UTC: attempt 2 on the frame time of the guards, result (job `m1-dev-i`)

The physics holds: the straight hit at 8.5 m/s has no inverted tet, depth
0, no energy gain, speed back 2.9 m/s. The tests of the game scenes pass
(11 of 11). Jelly T3, quiet GPU, 5 rounds in turns
(`runs/m1/guard_cost6q_jelly_T3.json`; mean / median / p99 / mean of the
10 slowest, ms):

| Variant | Absolute | Price |
|---|---|---|
| no guard | 5.62 / 5.48 / 8.91 / 8.12 | |
| room | 5.72 / 5.50 / 9.34 / 8.43 | +0.10 / +0.02 / +0.43 / +0.31 |
| room and tets | 6.04 / 5.66 / 11.33 / 10.11 | +0.42 / +0.17 / +2.42 / +1.99 |
| room and tets, grid build 32 with scatter | 5.78 / 5.47 / 9.92 / 9.34 | +0.16 / -0.01 / +1.00 / +1.22 |

**Verdict: FAIL by the numbers, in one of two.** The median frame passes
(+0.17 ms against at most +0.40 ms). The slowest frames fail (+1.99 ms
against at most +1.3 ms, and +1.63 ms before: no gain there). The change
stays: the mean price of both guards falls from +0.78 ms to +0.42 ms.

Why the hit frames keep their price: the frame stands toward the wall in
a hit, so the whole body moves at the launch speed in the solver frame.
Each projection then moves every vertex by up to the DAT radius (8.5 mm),
more than the inscribed radius of a tet, and every tet runs its 7 splits.
A test in the frame of the tet (relative motion only) is not valid: the
room cuts the vertices at the wall to zero and leaves the others, so the
fractions of one tet are not alike. This price is the price of zero
inverted tets in a hit. I stop the attempts on it here (2 of 4 used) and
take the readings of the gate (`m1guardtimes`) to decide on the default.

### 2026-12-07, 11:30 to 11:45 UTC: queue 8, the first commit, the E2E on the real solver

- **Queue 8** (`m1-queue-8`) replaces queue 7. Order: the wall hits with
  the part loads (both presets), the price of the guards on a quiet GPU
  for T1 to T3, `m1guardtimes1` (timed), `m1guard1`, `m1guardspeed1`, the
  landing, the flight and the prop with the guards, the owed timed sweeps
  (`m1times` 1 to 3, `m1guardtimes` 2 and 3, `m1btimes` 2 and 3,
  `m1bgametimes` 1 to 3), then runs 2 and 3 of the guard grids and the cap
  ladders. The clothes proof reads `runs/BENCH_ACTIVE` now, so the timed
  steps are in the queue again.
- **Jelly wall hits: every row passes, 4 to 34 m/s, five leads**
  (`docs/M1_RESULTS.md`, section 6). Without a guard the head-first hit
  fails at 8.5 m/s (5,389 inverted tets, depth 28 mm) and at 20 m/s
  (6,317, depth 160 mm, energy gain 1.67).
- **The host suite** (`tests/physics tests/server -m "not gpu"`): 253
  pass, 1 fails: `tests/server/test_soak.py::test_free_mode_memory_soak`
  (45 ticks in 2 s against 50). It fails alone too and with none of my
  files in its path: the stand-in makes 22 ticks a second under the memory
  trace since the newer stand-in work on `main`. Not mine to change. It
  goes to the orchestrator.
- **Commit `c250ef8` on `main`** (40 files by explicit path, after
  `scripts/prepush_scan.py --all`: clean, 406 files). No push.
- **E2E against `NedoBackend`** (`tests/server/e2e_nedo.py`, headless, the
  GPU shared with the wall hits, so not a gate run): every function check
  passes (grab, throw with hit events, pin under flipped gravity, preset
  change, Rubber refused). Latency median 32.6 ms and 95th percentile
  49.8 ms (limits 60 and 90). Frame time 95th percentile 16.7 ms (limit
  16.7). The check failed on 16.700000000004: the clock of the page has
  steps of 0.1 ms and the frame time is a difference of two large stamps.
  The comparison now allows 1e-6 ms for this float rounding. This is not
  a weaker gate. Warm start of the server: 4.7 s to "ready", and
  `/healthz` gives the phase and the progress from the first second.
- **A trial switch for the guards in the game:** the environment variable
  `SQUISHY_GUARDS` (`none`, `room`, `guard`) in
  `physics/game_settings.py`. The default stays `none` until the timed
  gate runs with the guards are in. Test:
  `test_guards_of_the_game_settings`.
- **The cold start.** `e2e_nedo.py --cold --start-only`: 10.8 s and 30.8 s
  to "ready" with empty kernel caches (14 Warp modules, the Triton
  kernels), on a shared machine. A fault of the script showed up: wsl.exe
  gives the command to a Linux shell inside double quotes, so that shell
  expanded `$COLD` to nothing before bash ran. The first run then used
  `/warp` and `/triton` as cache folders (empty, so the reading is still a
  cold one) and `rm -rf` got no argument. I escaped each `$`, added a
  check that the folder ends in `/cold_start` before the removal, and
  removed the two stray folders (made by this run, checked by their time).

### 2026-12-07, 11:55 UTC: the fast hits are valid but not faithful yet. The sixth guard of the port

Queue 8 finished the wall hits. Gummy: 30 of 32 guarded rows pass. Two
rows have one self intersection for a moment (20 m/s in the direction of
T3, 34 m/s front first). The range tool allows none.

A flight in a frame at rest (`m1_range.py flight`, world frame, both
guards, Jelly, spin 6 rad/s, 2 s; `runs/m1/range_flight_trial.json`):

| Speed, m/s | Largest error of the mean velocity, m/s | Checks |
|---|---|---|
| 8.5 | 0.58 | pass |
| 11 | 0.73 | pass |
| 14 | 0.41 | pass |
| 16 | 9.4 | pass |
| 18 | 30.7 | fail: self intersection at frame 51 |
| 20 | 25.0 | fail: self intersection at frame 36 |
| 26 | 28.1 | fail: self intersection at frame 2 |
| 34 | 34.7 | fail: self intersection at frame 2 |

The same flight in the moving frame keeps its speed to 0.06 m/s at every
speed. With the room guard only the frame at rest gives the same 0.40 m/s
at 14 m/s and inverted tets at 20 m/s. So this limit is not the tet guard.
It is the travel budget of a substep: a vertex moves at most the DAT
radius (8.5 mm) or a part of its tet in one projection, and a substep has
about 18 projections. The real limit of the speed in the solver frame is
near 14 m/s, not the 45.9 m/s of the formula.

What it means for the wall hit: in a hit the frame stands toward the
wall, so the body moves at the launch speed in the solver frame. **Above
about 14 m/s the truncation brakes the body, not only the wall.** The
rows of 20 to 34 m/s pass every check, but their loads and their crush
are not those of a true hit at that speed. This is why the crush of Jelly
does not go up above 14 m/s.

The port has an answer that I did not take yet: its predictor goes on
while it makes progress. Here the predictor stops when no vertex is at
the DAT radius, also when the tets cut vertices that could go on in a
next round, and it has a cap of 8 rounds.

**Attempt 1 on the faithful hit speed, hypothesis before the change:**
with a predictor that goes on while a cut vertex makes progress (at least
5% of the DAT radius in a round), and a cap of 48 rounds, the flight of
Jelly in a frame at rest with both guards keeps its speed at 20, 26 and
34 m/s (the largest error of the mean velocity at most 5% of the speed
over 2 s, and no failed check). The price is frame time only in the
substeps that need the rounds. The defaults stay (8 rounds, no progress
rule), so no old result changes.

### 2026-12-07, 12:10 UTC: attempt 1 on the faithful hit speed passes (jobs `m1-dev-j`, `m1-dev-k`). Its price

The predictor rule of the port is in (`SimSettings.predictor_rounds`,
`predictor_progress`, `GameDAT.again`, a patch of the vendored predictor
loop, `PATCHES.md`, "Predictor rounds"). The guard set is `range` in
`physics/grids.py`: both guards, 48 rounds, the progress rule.

Flight of Jelly in a frame at rest, both guards, the new rule
(`runs/m1/range_flight_trial_p48.json`): the largest error of the mean
velocity is 0.047 m/s at 14 m/s, 0.060 at 20, 0.084 at 26 and 0.099 at
34 m/s. No check fails. **PASS** (the limit was 5% of the speed. Before:
9.4 m/s lost at 16 m/s, a failed check from 18 m/s up).

Head-first wall hits of Jelly with the rule pass every check from 8.5 to
34 m/s (`runs/m1/range_wall_p48_jelly.json`). The crush of the head is
17, 25, 23, 21 and 20 J/kg at 8.5, 14, 20, 26 and 34 m/s. So the crush of
Jelly really stops near 25 J/kg. It is the material, not the truncation.

The price (Jelly T3, quiet GPU, side by side; mean / median / p99 / mean
of the 10 slowest, ms; `runs/m1/guard_cost8q_jelly_T3*.json`):

| Variant | 8.5 m/s | 20 m/s | 34 m/s |
|---|---|---|---|
| no guard | 6.04 / 5.79 / 11.75 / 9.77 | leaves the room | leaves the room |
| room | 6.17 / 5.89 / 10.87 / 9.42 | 6.73 / 6.32 / 18.59 / 12.97 | 7.97 / 5.56 / 52.83 / 34.75 |
| room and tets | 6.29 / 5.83 / 13.42 / 11.10 | 6.77 / 6.11 / 18.76 / 14.04 | 6.27 / 5.59 / 21.05 / 12.57 |
| range | 7.09 / 6.43 / 21.55 / 15.65 | 10.71 / 8.05 / 50.21 / 30.10 | 11.10 / 8.38 / 46.59 / 37.00 |

The rule costs +0.6 ms on the median frame of T3 at 8.5 m/s (flight, where
it does nothing) and +4.5 ms on the slowest frames. That is too much for
the play room.

**Attempt 1 on the price of the predictor rule, hypothesis before the
change:** two changes bring the price of `range` over "room and tets" in
Jelly T3 at 8.5 m/s to at most +0.15 ms on the median (from +0.60) and at
most +2.0 ms on the mean of the 10 slowest frames (from +4.55), and the
flight at 34 m/s in a frame at rest still keeps its speed to 5%. (a) The
reset of the flag moves into the first kernel of the projection (it was
one more node of the graph in each projection). (b) Progress is a move of
25% of the DAT radius in a round (2.1 mm), not 5%.

### 2026-12-07, 12:15 UTC: attempt 1 on the price of the predictor rule, result (job `m1-dev-l`)

Jelly T3 at 8.5 m/s, quiet GPU, 5 rounds (`runs/m1/guard_cost9q_jelly_T3.json`;
mean / median / p99 / mean of the 10 slowest, ms):

| Variant | Absolute | Price over "no guard" |
|---|---|---|
| no guard | 5.60 / 5.45 / 8.79 / 7.94 | |
| room | 5.72 / 5.55 / 9.53 / 8.50 | +0.12 / +0.10 / +0.75 / +0.56 |
| room and tets | 5.95 / 5.63 / 11.46 / 10.07 | +0.35 / +0.18 / +2.68 / +2.13 |
| range | 6.34 / 5.90 / 15.77 / 11.94 | +0.73 / +0.45 / +6.99 / +4.00 |
| room and tets, grid build 32 with scatter | 5.85 / 5.45 / 10.38 / 9.49 | +0.25 / -0.00 / +1.59 / +1.55 |

`range` over "room and tets": +0.27 ms on the median (the limit of the
hypothesis was +0.15: **FAIL**) and +1.87 ms on the slowest frames (limit
+2.0: pass). The flight in a frame at rest keeps its speed: the largest
error is 0.09, 0.12, 0.10 and 0.22 m/s at 14, 20, 26 and 34 m/s. The
changes stay (the price was +0.60 and +4.55 ms). I stop here: the rule is
for the fast hits of the Range, and the plain guards stay as the cheaper
set.

T3 at 34 m/s (`guard_cost9q_jelly_T3_v34.json`): `range` has 8.87 ms mean,
41 ms p99 and 30 ms on the 10 slowest frames. "Room and tets" has 6.19,
21.5 and 12.4 ms, but it brakes the body by truncation. So a faithful hit
at 34 m/s costs two or three frames of 30 to 40 ms at the impact.

New grids: `m1range`, `m1rangetimes`, `m1rangespeed`. Queue 9 (job
`m1-queue-9b`) replaces queue 8: the wall hits with the predictor rule
come first (`runs/m1/range_wall_p48_<preset>.json`), then the price for
T1 to T3 on a quiet GPU, then the timed and the gate sweeps of both sets.
The rows of job J with 5% progress are in `range_wall_p48_share5_jelly.json`.

### 2026-12-07, 12:25 UTC: state note (commit `3348063` on `main`, no push)

What runs: job `m1-queue-9b` (`runs/jobs/m1-queue-9b/log.txt`). Its steps,
in order, each resumable:

1. Wall hits with the set `range`, both presets
   (`runs/m1/range_wall_p48_<preset>.json`).
2. The price of each guard set for T1 to T3, both presets, on a quiet GPU
   (`runs/m1/guard_cost10q_<preset>_<test>.json`).
3. `m1guardtimes1` and `m1rangetimes1` (timed).
4. `m1guard1`, `m1range1`, `m1guardspeed1`, `m1rangespeed1` (gates).
5. The landing, the flight and the prop with `guard`.
6. `m1times` 1 to 3, `m1guardtimes` and `m1rangetimes` 2 and 3, `m1btimes`
   2 and 3, `m1bgametimes` 1 to 3 (timed).
7. Runs 2 and 3 of the gate grids, then the cap ladders of the springs.

To hold the queue between two steps: make the file `.local/fable/GPU_HOLD`.
To go on: remove it. To restart after a stop: start the same script under
a new job name. Done steps are skipped.

What to do when it ends:

1. `python scripts/m1_report.py` for the gate tables. Put the verdict of
   attempt 4 on `sim_p99` (the grid build) and the timed price of each
   guard set into `docs/M1_RESULTS.md`, sections 2 and 4.1.
2. Decide the default of the game by the timed rows: `GUARDS` in
   `physics/game_settings.py` ("none", "guard" or "range").
3. From `m1guardspeed` and `m1rangespeed` (three runs each): the highest
   speed that passes every gate goes into `SPEED_CAP` and `LIMITS`.
4. Section 6: replace the tables by the rows of `range` when both presets
   are done. Section 7: the landing, the flight and the prop.
5. The gate run of the E2E (a visible window, a quiet GPU):
   `tests/server/e2e_nedo.py --headed`.

### 2026-12-07, 12:45 UTC: wall hits with `range`, and run 1 of the timed guard sweeps

- **Wall hits with `range`: 64 of 64 rows pass** (Jelly and Gummy, five
  leads, 4 to 34 m/s, and the direction of T3). No self intersection.
  The crush of Gummy stops near 60 J/kg. Section 6 of the results has
  these tables now.
- **`m1guardtimes1` and `m1rangetimes1`** (timed, every row clean,
  `sim_p99`, limit 12 ms). Jelly T3: none 8.97, `room` 9.86, `guard`
  **12.83**, `guard` with the grid build 32 with scatter 11.32, `range`
  **15.77**, `range` with that grid build **14.45**. Gummy T3: 8.13, 8.48,
  10.09, 8.43, 9.74, 8.73. T1 and T2 pass in every row (5.65 to 7.76).
  One run of three. No verdict yet.
- The side-by-side price for T1 and T2 (`guard_cost10q_*`): each set
  costs +0.05 to +0.3 ms on the mean and at most +0.9 ms on the slowest
  frames. The reading of Jelly T3 in that batch has a baseline of 7.74 ms
  (5.6 ms in four other readings), so I do not use it.

### 2026-12-07, 14:40 UTC: gate sweeps with the guards, run 1

- **`m1guard1` and `m1range1`: 6 of 6 rows valid each.** T1, T2 and T3 at
  8.5 m/s pass every gate of section 11 (but the frame time, which is the
  timed sweep) with the set `guard` and with the set `range`, for Jelly
  and for Gummy.
- **`m1guardspeed1`** (the speed ladder of T3 with `guard`, 16 of 18 rows
  done; a row takes 7 to 10 minutes, because each speed needs its own
  reference run):

  | Speed, m/s | Jelly: gates that fail | Gummy: gates that fail |
  |---|---|---|
  | 8.5 | none | none |
  | 10 | one-frame error | none |
  | 12 | `K_ref`, one-frame error | none |
  | 14 | `K_ref`, one-frame error | `K_ref`, one-frame error |
  | 16 | `K_ref`, one-frame error | one-frame error |
  | 19 | `K_ref`, one-frame error, step scale | `K_ref`, one-frame error |
  | 25 | the same | `I_self`, `K_ref`, one-frame error |
  | 30, 40 | the same | (they run) |

  The depth gate, "finite", "no inverted tet" and "no energy gain" pass in
  every row. The gates that fail are the gates of convergence: K = 10
  iterations are too few for a hit above 8.5 m/s (Jelly) or 12 m/s
  (Gummy). So by the gates of section 11 the cap with `guard` is 8.5 m/s
  for Jelly and 12 m/s for Gummy in this run. `m1rangespeed1` is next.

### 2026-12-07, 16:45 UTC: the speed ladder with `range`, run 1 (13 of 18 rows)

- The last rows of `m1guardspeed1`: Gummy at 30 m/s fails `K_ref` and the
  one-frame error. Gummy at 40 m/s fails these two, `I_self` (1) and the
  step scale.
- **`m1rangespeed1`** (the speed ladder of T3 with `range`). Jelly is
  complete, Gummy runs:

  | Speed, m/s | Jelly: gates that fail | Gummy: gates that fail |
  |---|---|---|
  | 8.5 | none | none |
  | 10 | `K_ref`, one-frame error | none |
  | 12 | `K_ref`, one-frame error | one-frame error |
  | 14 | `K_ref`, one-frame error | one-frame error |
  | 16, 19, 25 | `K_ref`, one-frame error, step scale | (they run) |
  | 30 | `I_self` (2), `K_ref`, one-frame error | (they run) |
  | 40 | `K_ref`, one-frame error | (they run) |

- **`range` does not raise the cap of the gates.** Jelly passes at
  8.5 m/s only, as with `guard`. Gummy passes to 10 m/s (12 m/s with
  `guard`: at 12 m/s the worst frame differs by 8.9 mm with `range` and by
  2.6 mm with `guard`). One run of three.
- **What the two gates say.** `K_ref` fails when the reference does not
  settle: one more doubling of the iterations still moves the frame by
  more than 0.3 mm at 3840 iterations. So from 10 to 14 m/s the hit has no
  settled reference at `dt` 1/300 s. The one-frame error is then a
  distance to a reference that moves. It is large in the frames of the
  impact only: the mean over all states stays below 1.8 mm at every
  speed, and the worst frame is 9 to 70 mm from 12 m/s.
- So more iterations in the frames of an impact (`K_BURST`) are not the
  cure: the reference with 3840 iterations does not settle either. The
  cause is in the size of the step at the impact (a substep moves 47 mm
  at 14 m/s and 113 mm at 34 m/s, and the truncation radius is 8.5 mm).
  The candidate cure is a shorter substep in the frames of an impact. It
  is not tried: it is a new mechanism, and the frame time of such frames
  goes up in proportion.
- **The facts for the decision on the speed of the Range** (14 to 34 m/s
  in docs/RANGE.md):
  1. By the gates of section 11 the cap is 8.5 m/s (Jelly) and 10 to
     12 m/s (Gummy). `SPEED_CAP` stays 8.5 until three runs say more.
  2. Above the cap a hit with `range` is valid (finite, no inverted tet,
     no energy gain, depth gate, 64 of 64 wall hits with no self
     intersection) and it keeps its speed to the wall. It is not proved
     to be converged: the loads of such a hit are plausible, not exact.
  3. `I_self` is not zero in two ladder rows of T3 (Jelly 30 m/s with
     `range`, Gummy 25 and 40 m/s with `guard`).

### 2026-12-07, 17:45 UTC: the ladder with `range` is complete; landing, flight and prop with `guard`

- **`m1rangespeed1`, Gummy:** 8.5 and 10 m/s pass. 12 and 14 m/s fail the
  one-frame error only (8.9 and 8.4 mm, the reference settles). From
  16 m/s `K_ref` fails too. `I_self` is 2, 5 and 22 at 25, 30 and 40 m/s.
  Correction of the note of 16:45: "no settled reference from 10 to
  14 m/s" is true for Jelly. For Gummy with `range` the reference settles
  at 12 and 14 m/s, and 10 iterations are too few there.
- The table of both ladders is in section 4.3 of the results.
- **Landing with `guard`** (feet first, 10 or 30 m/s along the floor, 3, 6
  or 10 m/s into it): the depth is 0.0 mm and no tet is inverted in all
  12 rows. Gummy passes 6 of 6. Jelly passes 4 of 6 (`I_self` 4 at 10 and
  6 m/s, energy +1.07 % at 30 and 3 m/s). Jelly still slides at 16 to
  18 m/s after 74 m.
- **Flight with `guard`:** the moving frame carries 50 m/s for both
  presets (shape difference at most 9.6 mm for Jelly, 3.9 mm for Gummy).
- **Finding: Gummy loses its speed in flight.** Its damping of 1 /s (the
  ruling of M0) acts on the whole velocity: 20 m/s falls to 2.7 m/s in
  2 s, a fall cannot pass 9.8 m/s, and a launch loses 1 m/s for each metre
  of flight. For the Range this is a design fact. Candidate change: a
  damping on the motion relative to the body only. It needs the mean
  velocity in the predictor of the energy (a live buffer), and the gates
  of Gummy must run again. Not started: the queue must end on one state
  of the code.
- **Prop with `guard`** (a kinematic ball into the front): Jelly passes
  2 and 4 m/s and fails from 6 m/s (depth 5.8 mm, then a runaway to
  117 m/s). Gummy passes to 6 m/s and fails from 8.5 m/s (depth 7.8 mm).
  `KINEMATIC_SPEED_CAP` is 6.0. By this run it must be 4.0. I change it
  when the queue has ended, with the other limits.
- Rule for myself: no change of `physics/`, `server/` or `scripts/` while
  queue 9b runs. Its timed rows must come from one state of the code.

### 2026-12-07, 18:30 UTC: the timed sweeps, three runs each

- **`m1times` (the M1 gate at 12 ms, no guard): 18 of 18 rows pass.**
  Jelly T3 9.12 / 9.02 / 8.48 ms, Gummy T3 7.70 / 7.75 / 7.65 ms.
- **The guards, `sim_p99` of T3 at 8.5 m/s, runs 1 / 2 / 3:**
  - `room`: Jelly 9.86 / 9.44 / 9.58, Gummy 8.48 / 7.71 / 8.03. Passes.
  - `guard`: Jelly **12.83** / 11.18 / **12.14**, Gummy 10.09 / 9.81 /
    8.77. Jelly fails in 2 of 3.
  - `guard` with the grid build 32 with scatter: Jelly 11.32 / 10.24 /
    9.61, Gummy 8.43 / 8.64 / 8.07. Passes.
  - `range`: Jelly **15.77** / **16.67** / **14.95**, Gummy 9.74 / 9.49 /
    10.26. Jelly fails.
  - `range` with that grid build: Jelly **14.45** / **12.58** /
    **13.20**, Gummy 8.73 / 8.29 / 8.85. Jelly fails.
- **Attempt 4 on `sim_p99` (the grid build), verdict: fail by the numbers
  of its hypothesis.** T3 falls by 0.8 ms or more for Jelly only (1.30 ms
  on the proxies, 0.95 ms on the solver of the game). Gummy 0.3 to
  0.6 ms, Rubber 0.1 to 0.2 ms. The change stays as an option: no T3 row
  is slower in the median, and it is what makes `guard` pass.
- **On the solver of the game every candidate of attempt 4 passes 12 ms
  in three runs, Rubber too** (K 15, at most 9.46 ms). The other gates of
  Rubber on the solver of the game decide if it can come back.
- **Polluted rows.** Six timed rows had other GPU load in the reading
  before them (8 to 24 % utilisation, 300 to 850 MiB more memory): four
  Jelly rows of `m1rangetimes2`, one Rubber row of `m1bgametimes2`, and
  one Gummy row of `m1bgametimes3` (13.72 ms on T2, 5.69 ms in the
  re-run). The tool counted them as clean. I moved each to the folder
  `polluted` of its sweep and ran the sweeps again (job `m1-rerun-1`).
  The tables hold the new rows.
- **Decision: the default `GUARDS` stays "none" until the gates of
  section 11 pass with `guard` and the grid build 32 with scatter** (the
  candidate default). Job `m1-gates-b` runs them three times from a grid
  file (`.local/fable/grid_m1guardb.json`, made from
  `grids._m1guard("gates", ("guard",), builds=("scatter32",))`), and
  `m1bgame` three times. No code changes while queue 9b runs.
- `range` cannot be the default of the play room (Jelly fails the frame
  time). It stays the set for a faithful hard hit in the Range.

### 2026-12-07, 18:31 UTC: the GPU is freed for the owner

- Order of the orchestrator, urgent: the owner tests the WebGPU page in
  the browser, it lagged and crashed under the GPU load. This counts as a
  game. Hold all GPU work, mark the rows since 10:20 local (18:20 UTC) as
  not valid, do CPU work until "GPU free".
- Done at 18:31 UTC: the queue `m1-queue-9b` and the job `m1-gates-b` are
  stopped (their scripts first, then the sweep processes).
  `runs/PHYSICS_ACTIVE` and `runs/BENCH_ACTIVE` are removed,
  `.local/fable/GPU_HOLD` is set. GPU utilisation 0 %. One process on the
  GPU is not mine and I left it: `python -m training.night`.
- No timed row of mine ran since 18:20 UTC (the last one ended at
  18:06 UTC). 16 untimed gate rows ran since 18:20 UTC (14 of
  `m1rangespeed2`, 1 of `m1guardb2`, 1 of `m1bgame1`). They are in the
  folder `not_valid_gpu_shared` of their sweep. The sweeps run them again.
- Results that are valid and new (all before 18:20 UTC):
  - `m1guard1` to `m1guard3`: 18 of 18 rows valid, no inverted tet.
  - `m1range1` to `m1range3`: 17 of 18. Jelly T3 fails the one-frame
    error in run 3 (3.5 mm against 3 mm).
  - `m1guardb1`: 6 of 6. `m1bgame1`: 11 of 11 so far (Gummy with no
    damping passes T1 to T3, Rubber passes T1 and T2, T3 is owed).
  - `m1guardspeed2`: Jelly passes 8.5 and 10 m/s, Gummy to 12 m/s.
- **Cause and cure.** My untimed sweeps yield to a game by its folder and
  to `runs/BENCH_ACTIVE`. A WebGPU page in a browser is in no game folder,
  so no tool saw it. New: the file `runs/OWNER_ACTIVE` counts as a game
  (`physics/benchenv.py`, `owner_active`, `game_processes`,
  docs/AGENTS.md). While it is present, every sweep and range tool starts
  no new row, and no timing beside it counts. I set it at 18:45 UTC. The
  one who sends "GPU free" removes it, or I remove it then.
- A second finding from the polluted rows of 17:38 to 17:58 UTC: the
  clean check of a timed row let 8 to 24 % of other GPU load pass (the
  limit is 35 %). That was most probably the same page. I keep the limit
  (the M0 readings of an idle desktop are 7 to 8 %), and I check the load
  record of each timed row by hand before I count it.

State note (what to do on "GPU free"):

1. Remove `runs/OWNER_ACTIVE` and `.local/fable/GPU_HOLD`.
2. Start `.local/fable/m1_queue_10.sh` under the job name `m1-queue-10`
   (`scripts/run_detached.ps1`). It holds what the two stopped jobs owed:
   `m1guardb2`, `m1guardb3`, `m1bgame1` to `m1bgame3`, `m1rangespeed2`,
   `m1guardspeed3`, `m1rangespeed3`, the cap ladders, the spring report.
3. If `m1guardb` is 18 of 18: set `GUARDS = "guard"` with the grid build
   32 with scatter as the default of the game (a new guard set in
   `physics/grids.py`), run the host suite and the GPU suite, then the
   timed gate of item A again with it.
4. `KINEMATIC_SPEED_CAP` 6.0 to 4.0 (section 7.3). `SPEED_CAP` stays 8.5
   for both presets unless three runs of a ladder pass more for the
   lowest preset (Jelly: no). `LIMITS`: `body_speed_max_mps` 8.5,
   `prop_speed_max_mps` 4.0.
5. The E2E gate run (`tests/server/e2e_nedo.py --headed`, quiet GPU).
6. Open design facts for the orchestrator: the speeds of the Range are
   above the cap of the gates (4.3), Gummy loses speed in flight (7.2),
   Rubber may come back at 12 ms (section 2).
- Host suite with the GPU hidden, after the flag change
  (`tests/physics tests/server -m "not gpu"`): 330 passed, 5 skipped,
  **1 failed**: `tests/server/test_soak.py::test_free_mode_memory_soak`
  (48 ticks against 50). It is the pace test of the stand-in backend
  under `tracemalloc`. It failed before in the same way on a loaded host
  (45 and 46 ticks) and passed in a later run. It reads no file that I
  changed. Not my file: reported, not changed.
- `KINEMATIC_SPEED_CAP` 6.0 to 4.0 (`physics/game_settings.py`): a
  kinematic ball at 6 m/s gave Jelly a runaway in the one run with
  `guard`. 4 m/s passes for both presets. Queue 10 has the ball three
  times with no guard and with the candidate default (speeds 2 to 6 m/s).
  `prop_speed_max_mps` gets its number from these.
- The candidate default is a named grid now: `m1guardb` in
  `physics/grids.py` (the same rows as my grid file: the 6 done rows of
  `m1guardb1` match by their keys). Queue 10 uses the name.
