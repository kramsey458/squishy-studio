# M1 results: the playable core on the real solver

Status: in work. Each section says what is measured and what is owed.
The log of the work is `docs/worklog/fable-m1.md`. The rulings of M0 are at
the top of `docs/M0_BENCHMARKS.md` and stand.

Machine: one NVIDIA GeForce RTX 4080 SUPER (16 GB), Windows 11 with WSL2.
Every timed number comes from a run that held `runs/BENCH_ACTIVE`, after a
clean reading of the GPU load. A run with outside load does not count.

## 1. Item A: the frame time in play (at the true pace of 60 Hz)

**The gate:** one frame every 16.67 ms. 5 s of rest at 60 Hz, then the test
once, then the test again and again. T2 and T3 `sim_p99` at most 12 ms in
three runs, and the first hit after the 5 s rest inside 12 ms.

**Result: FAIL on one number.** Jelly, T3, the first hit after the rest:
one run of three is over the limit, on both paths. Everything else passes.

| Path | Preset | Test | `sim_p99`, three runs, ms | First run after the rest, ms | Result |
|---|---|---|---|---|---|
| Collider meshes (the M0 scenes) | Gummy | T2 | 7.33, 7.25, 7.05 | 6.33, 6.47, 7.22 (p99) | pass |
| | Gummy | T3 | 8.47, 9.17, 8.56 | 8.50, 8.46, 9.03 (first hit) | pass |
| | Jelly | T2 | 7.03, 7.92, 7.30 | 8.24, 6.92, 6.02 (p99) | pass |
| | Jelly | T3 | 10.15, 9.80, 9.90 | 11.86, 10.60, **12.08** (first hit) | FAIL by 0.08 ms |
| The game (analytic room, kinematic box) | Gummy | T2 | 5.55, 6.40, 5.89 | 5.39, 6.57, 5.88 (p99) | pass |
| | Gummy | T3 | 8.27, 8.48, 7.51 | 8.22, 9.14, 9.52 (first hit) | pass |
| | Jelly | T2 | 5.59, 5.74, 6.56 | 5.62, 5.58, 6.17 (p99) | pass |
| | Jelly | T3 | 9.61, 8.82, 9.64 | 9.73, 9.11, **12.33** (first hit) | FAIL by 0.33 ms |

Files: `runs/m1/gate_*.json` and `runs/m1/game_*.json`
(`python scripts/m1_report.py pace --prefix gate_` and `--prefix game_`).
"First hit": the slowest frame of the first wall hit of the first T3 run
after the rest (decision D3 of the log). For T2 the column is the p99 of
the first run.

### 1.1 What was measured before the rule

With no keep-warm rule the finding of the M0 review is confirmed. At rest
at 60 Hz the GPU clock falls from 2805 MHz to about 1900 MHz, and then:

| Case (collider meshes, no rule) | Rest median, ms | First run after the rest, ms | Play `sim_p99`, ms |
|---|---|---|---|
| Jelly T3 | 5.13 and 5.38 | **13.31 and 13.67** (first hit, limit 12) | 11.46 and 11.64 |
| Jelly T2 | 6.10 | 7.92 | 8.63 |
| Gummy T3 | 5.83 and 6.19 | 10.52 and 10.97 | 11.13 and 10.51 |
| Gummy T2 | 6.43 | 9.00 | 9.55 (median 7.15, against 5.41 with a warm GPU: 32% more) |

### 1.2 The rule of the game

**The solver never lets the GPU rest** (`physics/keepwarm.py`). A thread
of its own does light GPU work (a few operations on 262,144 values, about
0.1 ms each time) whenever no frame runs, and it stops for each frame. It
holds the full clock. The backend owns it, because the server and not the
backend owns the time between two frames. Measured against steady work in
the frame loop for all the free time (`fill:1.0`): the same effect.

A true pause (no frame at all for 5 s, as with no player connected) is a
second case. The first two frames after it cost 82 and 68 ms with no rule.
Light work for 0.3 s before the first frame does not help (14 to 28 ms for
13 frames): light work holds a clock that is up, it does not bring a clock
up. The keep-warm thread rests after 0.5 s with no frame, so that a server
with no player does not heat the GPU. For the first frame after such a
pause the backend can run a heavy burst first (`pause_burst`, with the
"busy" message of the protocol). Its length is not measured yet (owed):
until then it is 0, and the first two frames after a true pause are slow.
This case is measured on the collider-mesh path only.

### 1.3 The failed number

This is attempt 1 on item A (the keep-warm thread). It fails by 0.08 ms on
the collider-mesh path and by 0.33 ms on the game path, in one run of
three each. What the runs show:

* The usual first hit of Jelly T3 on the game path costs 9.1 to 9.8 ms.
  The limit is 12 ms, so the margin of a quiet run is about 2.3 ms.
* In the failed run on the game path every frame of the first run is
  slower (flight 5.6 to 6.1 ms against 4.7 to 4.8 ms in the other runs),
  and two frames of 12.3 and 11.5 ms sit where the play median is 6.0 ms.
  The run before it was marked not clean. The likely cause is GPU work of
  another program during the run, which the reading before the run cannot
  see. This is not proven, and the number stays a failure.
* Single frames over 12 ms also occur in continuous play (Jelly T3 run 1:
  3 of 714 frames, the slowest 14.07 ms. Jelly T2 run 3: 2 of 656, the
  slowest 15.16 ms). `sim_p99` passes with them.

What follows:

1. The tool now takes a load reading right after the first run too
   (`m1-pace-4`). A run with outside load in it does not count, for a pass
   as for a failure.
2. Item B is the real fix: a cheaper self-contact refresh makes the
   wall-hit frames cheaper, and those are the frames of the first hit. The
   gate of item A is run again after item B (section 2).

## 2. Item B: attempt 4 on `sim_p99` (a cheaper refresh)

**State: the change is in and tested. One timed run of three is done. In
that run Rubber fails with both builds, and Gummy with no damping passes
with both.** No verdict before runs 2 and 3.

### 2.1 The measurement before the change

`scripts/m1_refresh.py`, Jelly, the first wall hit of T3 (frame 15), clean
GPU, each stage of one refresh captured alone in a CUDA graph (each figure
holds about 6 us for the start of a graph). File `runs/m1/refresh_jelly.json`.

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

One refresh as a whole: 148 us. The candidate of M0 (a table of 32^3) saves
about 30 us of it. The larger part is the stable sort of the edge keys:
torch sorts up to 4,096 keys with a fast method, and Boop has 4,578 edges.
The Gummy reading of the same tool is not valid (host CPU at 74 to 99%)
and is not used.

Where the refreshes of a wall hit come from (read in the solver,
`nedo/solver/graph.py`): each substep walks from the old positions to the
inertial target in steps of at most `gamma * r_q / 2` = 8.5 mm for each
vertex, and each step that reaches that bound refreshes. A vertex with
8.5 m/s in the frame needs 28 mm a substep: 3.3 refreshes, the measured
3.24. The count follows the speed of the deformation, so the price of one
refresh is what can change.

### 2.2 The hypothesis (written before the change) and the change

The wall-hit frames pay for the grid build of each refresh. A grid build
with a table of 32^3 cells and a counting-sort scatter in place of the
stable sort makes one refresh cost at most 75 us in the isolated measure
(from 148 us), lowers the frames of the first wall hit of T3 by at least
1.0 ms and `sim_p99` of T3 by at least 0.8 ms.

One change: the grid build of a refresh (`_build_grid` of the vendored
`nedo/collision/hash.py` with its kernels, and `third_party/nedo/PATCHES.md`,
"Grid build"). `SimSettings.grid_side` and `grid_sort` choose it. The
defaults are the build of the release. The pairs are the same sets
(`tests/physics/test_grid_build.py`: six builds, two places, equal sets).

### 2.3 Readings

| Reading | Result |
|---|---|
| The builds side by side, untimed (beside the training, only the ratios count), one detection, us: | 64 stable 365, 32 stable 339, 64 scatter 187, 32 scatter 176, 16 scatter 178 |
| The same on a quiet GPU, median of 5 rounds, us (`runs/m1/refresh_builds_jelly.json`) | Jelly: 64 stable 180, 32 stable 167, 64 scatter 114, 32 scatter 110, 16 scatter 106 |
| (`runs/m1/refresh_builds_gummy.json`) | Gummy: 64 stable 144, 32 stable 129, 64 scatter 78, 32 scatter 74, 16 scatter 73 |
| `sim_p99` on the M0 proxies, both builds side by side (`m1btimes`), run 1 of 3 | the table below. Runs 2 and 3 owed |
| The same on the solver of the game (`m1bgametimes`) | owed |
| Every other gate with the new build (`m1b`, `m1bgame`) | owed |

`m1btimes1` (timed, every row with a clean reading before it, limit 10 ms,
`runs/sweeps/m1btimes1/`). "Release" is 64^3 with the stable sort,
"new" is 32^3 with the scatter. `sim_p99` in ms.

| Candidate | T1 release / new | T2 release / new | T3 release / new | Run 1 |
|---|---|---|---|---|
| Jelly, K 10, no damping | 6.44 / 6.10 | 7.06 / 7.54 | **10.36** / 9.28 | release fails T3 by 0.36 ms, new passes |
| Gummy, K 10, damping 1 /s | 6.51 / 6.24 | 7.68 / 9.13 | 9.47 / 9.07 | both pass |
| Gummy, K 10, no damping | 6.68 / 6.16 | 7.94 / 7.70 | 9.86 / 9.08 | both pass |
| Rubber, K 15, damping 1 /s | 8.49 / 8.20 | 9.35 / 9.47 | **10.31** / **11.01** | both fail T3 |

What run 1 says against the hypothesis:

* One refresh in the isolated measure: 74 us for Gummy (target: at most
  75) and 110 us for Jelly (target missed). The scatter gives almost all
  of the gain, the smaller table 4 to 5 us.
* `sim_p99` of T3: 1.08 ms lower for Jelly, 0.78 ms for Gummy with no
  damping, 0.40 ms for Gummy, and 0.70 ms **higher** for Rubber. T2 is
  higher in three of four pairs (by 1.45 ms for Gummy). One run for each
  cell does not separate these from the scatter of single runs (about
  0.5 ms in M0). Three runs decide.
* The release build of Jelly fails the 10 ms limit of M0 in this run
  (10.36 ms). M0 passed it in three runs. Reported as measured.

The tool ran three rows again, because their load reading was not clean
(Gummy T3 new, Jelly T1 release, Rubber T1 release). The folder holds both
files of each. The table holds the clean rows only.

## 3. Item C: `NedoBackend`, `GameEnergy`, the spring gate

`server/nedo_backend.py` implements the interface of `server/backend.py`
on `GameSim` (9 tests in `tests/server/test_nedo_backend.py` pass on the
GPU).

### 3.1 The spring gate: the ladders (untimed)

`scripts/m1_spring.py check`, rule D5 of the log: load in 1 s, hold 3 s.
The one-frame error on 24 states of the hold at most 3 mm. The largest
kinetic energy of the third second at most 1.05 times that of the second
second plus 0.5 mJ. `I_self` 0. The step scale does not diverge. Eleven
values from 500 to 80,000 N/m, two cases each (grab: by the head, by one
hand. Pin: both hands, one hand). Boop hangs with its weight of 49 N.

| Spring | Preset | One-frame error, mm | `I_self` | Values that fail | Strongest value that passes |
|---|---|---|---|---|---|
| Grab | Jelly | 0.08 to 0.30 | 0 | none | 80,000 N/m |
| Grab | Gummy | 0.28 to 0.47 | 0 | 3,000, 8,000 and 12,000 N/m (kinetic energy, the head case) | 80,000 N/m (2,000 N/m if every weaker value must pass too) |
| Pin | Jelly | 0.13 to 0.32 | 0 | none (1 inverted tet during the hold at 3,000, 5,000, 12,000 and 80,000, case "both hands") | 80,000 N/m |
| Pin | Gummy | 0.32 to 0.47 | 0 | none | 80,000 N/m |

The three failures of Gummy are bursts of 2 to 10 mJ late in the hold
(5 kg at 3 to 6 cm/s). A second run of the head case with a hold of 10 s
(`runs/m1/spring_long_gummy.json`) passes the rule at 2,000, 3,000, 20,000
and 80,000 N/m, so the verdict of the rule at a weak spring changes from
run to run. In that run the weak springs keep a motion of 4 to 13 mJ for
the whole 10 s (at 3,000 N/m it is larger in the last two seconds), and
the stiff springs stay at about 1 mJ. The stiff springs are the stable
ones.

Not decided yet: the values in `physics/game_settings.py` (they are still
the placeholders, 3,000 N/m with a cap of 300 N). The plan is 80,000 N/m
for grab and pin on both presets, if the force cap and the frame time
agree.

Owed: the force cap (the tug ladder, `check --kind cap --stiffness 80000`),
the frame time with a loaded spring (`time`, a quiet GPU), and the values
in `physics/game_settings.py`.

## 4. Item D: the speed cap and the parity targets

**State: the guards of the WebGPU port are in and stop the failure (section
4.1). The gate runs with the guards are owed. No limit is written into
HELLO yet (`LIMITS` holds no number).**

The ladder of launch speeds is the grid `m1speed` (T3 on the solver of the
game, every gate of T3, plus "no energy gain", at the speeds 8.5, 10, 12, 14, 16
and 19 m/s). `runs/sweeps/m1speed1/`, untimed, **without a guard**:

| Jelly, launch speed | Gates that fail | Inverted tets (the worst substep) | Depth, mm |
|---|---|---|---|
| 8.5 m/s | none | 4 | 0.0 |
| 10 m/s | one-frame error | 33 | 3.1 |
| 12 m/s | depth, `K_ref`, one-frame error | 125 | 6.9 |
| 14 m/s | depth, `I_self`, `K_ref`, one-frame error, step scale | about 6,400 | 250 (out of the room) |
| 16 m/s | the same | about 6,400 | 250 |

Without a guard the highest speed of Jelly that passes the gates is
8.5 m/s, the cap of M0. By the word of the parity target ("no inverted element") even
8.5 m/s does not pass for Jelly: 4 to 6 tets are inverted for 8 to 9
substeps at the first wall hit, in every run.

The parity targets (a ball at 32 m/s, a body at 19 m/s): **not reached and
not fully measured.** One trial run: a kinematic ball of 21.8 cm through
Boop at 8.5 m/s from the side fails (depth 98 mm, 4,085 inverted tets).
The ball from the front (`scripts/m1_range.py prop`, speeds from 2 m/s) is
not run. A ball with a finite mass is not built (the spec puts the rigid
coupling in M2), so `prop_mass_max_kg` has no measured value.

Two causes are found for the limit (the log has the numbers):

1. The room is a penalty of 10,000 N/m for each vertex. A thin part that
   arrives first (a hand, the feet) has too few vertices to stop the body
   and goes through the plane.
2. The speed of a pressure wave in the preset: 7.3 m/s for Jelly, 13.1 m/s
   for Gummy, 20.7 m/s for Rubber. A wall hit above it crushes the first
   layer. T3 puts 6.8 m/s into the wall, just under the value of Jelly.

Attempts on the speed (the gates stay):

| Attempt | Idea | Result |
|---|---|---|
| 1 | Hard planes of the room as a full clamp of the target, and a limit of 0.5 `v_max` on the frame. | **fail**: depth 7.1 mm |
| 2 | Attempt 1 plus the tets as DAT pairs. | **fail**: no inverted tet, but depth 37.5 mm and energy from 208 J to 11,741 J. The frame carried the vertices at the wall past the plane, and the clamp pulled them back in one substep |
| 3 | The guards of the WebGPU port, all of them together (section 4.1). | **pass** |

### 4.1 The guards of the truncation, from the WebGPU port

Big dawg brought the same solver in WebGPU to zero inverted tets (commit
`bcb66c0`, its worklog `docs/worklog/neon-webgpu.md`). The reference path
has the same guards now. They are two settings, both off by default, so
no old result changes its key: `hard_room` and `tet_dat`
(`physics/game_dat.py`, class `GameDAT`, with no change of the vendored
code).

| Guard of the port | In the reference path | Taken |
|---|---|---|
| Room DAT: the planes of the room in the truncation | `hard_room`. Each component of a displacement stops 10 um inside the plane. A vertex that is outside may not go further out, and is not pulled back | yes |
| Tet DAT: the 7 splits of each tet (4 vertex to face, 3 edge to edge) as DAT pairs, least distance 20 um | `tet_dat`. Two additions for the cost: a split clips with its first axis when that axis separates, and a tet whose vertices each move less than its inscribed radius skips its splits | yes |
| Plane guard on the frame: the moving frame never carries a vertex toward a plane that it can reach | part of `hard_room`. The port stops the frame for a whole chunk. Here `GameSim` plans the stop at the choice of the frame and applies it at the substep where the nearest vertex is one carry from the plane | yes, finer |
| Plane guard on the rigid pre-move | not needed: the reference has no rigid pre-move. Its predictor goes through the same truncation | no |
| The XPBD pass off | not needed: the reference has no XPBD pass | no |
| The predictor goes on while it makes progress | not taken yet. The predictor here stops after 8 rounds, which gives the formula `v_max` of 45.9 m/s at K = 10. No run of the Range reaches it (the launchers end at 34 m/s) | not yet |

**The result.** Jelly, straight at the wall at 8.5 m/s with one hand
first, no gravity (`runs/m1/range_smoke_guard*.json`):

| Guards | Inverted tets | Least J | Depth, mm | `I_self` | Least volume | Energy, J | Speed back, m/s |
|---|---|---|---|---|---|---|---|
| none | 6,192 | -83.6 | 62.0 | 13 | 0.10 | 208, then a gain | 2.6 |
| room | 474 | -0.98 | 0.000 | 0 | 0.56 | 208, no gain | 3.1 |
| room and tets | **0** | +0.002 | 0.000 | 0 | 0.58 | 208, no gain | 2.9 |

With both guards the straight wall hit of Jelly passes every check from
4 m/s to 34 m/s, for each of five leads (section 6). Without a guard
14 m/s left the room.

**What each guard costs in frame time.** Side by side in one process, the
variants in turns, 5 rounds, on a quiet GPU (`scripts/m1_guard_cost.py
--quiet`, which holds `runs/BENCH_ACTIVE`). Jelly, T3 at 8.5 m/s
(`runs/m1/guard_cost6q_jelly_T3.json`):

| Variant | Mean, ms | Median, ms | p99, ms | Mean of the 10 slowest frames, ms |
|---|---|---|---|---|
| no guard | 5.62 | 5.48 | 8.91 | 8.12 |
| room (with the frame guard) | 5.72 (+0.10) | 5.50 (+0.02) | 9.34 (+0.43) | 8.43 (+0.31) |
| room and tets | 6.04 (+0.42) | 5.66 (+0.17) | 11.33 (+2.42) | 10.11 (+1.99) |
| room and tets, with the grid build of item B (section 2) | 5.78 (+0.16) | 5.47 (-0.01) | 9.92 (+1.00) | 9.34 (+1.22) |

- **The room guard and the frame guard: about +0.1 ms on the mean, +0.3 to
  +0.4 ms on the slowest frames.** The frame guard is one small read-back
  in a rendered frame, only while the frame moves.
- **The tet guard: about +0.3 ms on the mean, +0.15 ms in flight, +1.7 to
  +2.0 ms on the frames of a hit.** In a hit the frame stands toward the
  wall, the whole body moves at the launch speed in the solver frame, and
  every tet runs its 7 splits in each projection. This is the price of
  zero inverted tets in a hit. Two attempts lowered the mean from
  +0.88 ms to +0.42 ms and left the hit frames as they are (the log has
  both).
- These are not gate readings. The gate readings with the guards are the
  sweep `m1guardtimes` (timed, three runs): **owed**. The default of the
  game (guards on or off) waits for them.

**Limits that are known with the guards on:**

1. A hit above the formula `v_max` (45.9 m/s at K = 10, 66 m/s at K = 18)
   loses speed in the truncation, because the frame stands toward the
   wall.
2. A hard hit of Jelly ends almost without bounce: the speed back is 4 m/s
   from 14 m/s to 34 m/s. The truncation at the plane takes the rest.
3. The friction at a hard plane comes from the penalty load, so a vertex
   that the clamp holds at the plane feels less friction than its true
   load gives.

Owed: `m1guard` and `m1guardspeed` (every gate of section 11 with the
guards, three runs), `m1guardtimes` (timed), the prop ladder with the
guards, a ball with a finite mass (M2 by the spec), and the numbers in
`SPEED_CAP`, `RUNAWAY_SPEED` and `LIMITS`.

## 5. Item E: the M1 gate

**State: not complete.**

| Part of the gate | Result |
|---|---|
| T2 and T3 pass with the analytic room, T2 with a kinematic weight. The M0 settings pass the gates of section 11 on the solver of the game (grid `m1gate`, T1 to T3, Jelly and Gummy, three runs, untimed) | **18 of 18 rows valid.** Caveat: Jelly T3 has 4 to 6 inverted tets at the first wall hit in each run (a check of the tool, not a gate of section 11) |
| The same at 12 ms (`m1times`, timed, three runs) | owed |
| The frame time at the pace of 60 Hz (item A) | fails on one number (section 1) |
| E2E for grab, throw, pin and preset change against `NedoBackend` (`tests/server/e2e_nedo.py`) | written, **not run** |
| The kernel compile time at the first start | not measured |
| The launcher shows progress during it | not checked |

## 6. The wall hit at speed and the load on each body part

**State: Jelly is done (one run). Gummy runs now. Untimed.**

This is the first measure of the Range (`docs/MVP.md`, draft 7, and
`docs/RANGE.md`): the hit, and what each part of Boop takes.
`scripts/m1_range.py recovery --head-on --lead <part>` throws Boop
straight at a wall, with no gravity, with one part first: one hand (the
rest pose), the head, the feet, the front or the back. Both guards are on
(section 4.1). Results: `runs/m1/range_wall_<preset>.json`.

The parts are `tet_part` of `assets/boop/boop.npz`. Boop has 5.76 kg: head
2.19 kg, torso 1.43 kg, pelvis 0.60 kg, each arm 0.38 kg, each leg 0.39 kg.

- **Load of a part:** the rate of change of the momentum of the part,
  without its weight. It is everything that pushes the part: the wall, and
  the rest of the body through its joint. The table has the highest mean
  over one rendered frame, in kN, and the same in g of the part. The file
  has the highest value of one substep too (`peak_n`).
- **Body:** the same for the whole body. It is the push of the wall on
  Boop, the number that a barrier of the Range reads.
- **Crush:** the measure of `docs/RANGE.md`, section 6: the elastic energy
  of the part for each kilogram, the highest mean over 50 ms.
- **Checks:** no inverted tet, depth at most 5 mm, `I_self` at most 3, no
  energy gain, finite.

**Jelly, straight at the wall, both guards on:**

| Lead | Speed, m/s | Checks | Body, kN | Head, kN (g) | Torso, kN (g) | Pelvis, kN (g) | Arm, kN (g) | Leg, kN (g) | Highest crush, J/kg | Least volume | Speed back, m/s | Shape back, s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| hand | 4 | pass | 0.77 | 0.40 (19) | 0.20 (14) | 0.08 (14) | 0.09 (23) | 0.11 (28) | 10 (arm_l) | 0.84 | 1.9 | 1.53 |
| hand | 8.5 | pass | 2.30 | 1.07 (50) | 0.66 (47) | 0.26 (45) | 0.24 (63) | 0.23 (60) | 20 (arm_l) | 0.58 | 2.8 | 1.78 |
| hand | 14 | pass | 4.43 | 1.86 (86) | 1.20 (85) | 0.50 (85) | 0.39 (104) | 0.40 (105) | 24 (arm_l) | 0.20 | 4.2 | 1.73 |
| hand | 20 | pass | 6.85 | 2.77 (129) | 1.73 (123) | 0.74 (126) | 0.53 (140) | 0.56 (147) | 21 (arm_l) | 0.30 | 4.4 | 1.40 |
| hand | 26 | pass | 9.42 | 3.75 (175) | 2.29 (163) | 1.00 (172) | 0.69 (185) | 0.72 (188) | 19 (arm_l) | 0.08 | 4.3 | 1.08 |
| hand | 34 | pass | 11.72 | 4.48 (208) | 2.93 (209) | 1.22 (209) | 0.78 (208) | 0.87 (227) | 18 (arm_l) | 0.13 | 4.3 | 1.07 |
| head | 4 | pass | 0.48 | 0.44 (20) | 0.22 (16) | 0.11 (18) | 0.07 (17) | 0.07 (19) | 4 (torso) | 0.84 | 1.8 | 0.97 |
| head | 8.5 | pass | 1.29 | 1.10 (51) | 0.59 (42) | 0.30 (51) | 0.22 (58) | 0.22 (58) | 16 (head) | 0.43 | 1.8 | 1.97 |
| head | 14 | pass | 3.32 | 1.84 (86) | 1.18 (84) | 0.52 (89) | 0.36 (96) | 0.39 (102) | 23 (head) | 0.18 | 4.2 | 1.87 |
| head | 20 | pass | 6.20 | 2.63 (123) | 1.72 (123) | 0.74 (127) | 0.50 (133) | 0.57 (150) | 22 (head) | 0.23 | 4.2 | 1.22 |
| head | 26 | pass | 8.90 | 3.43 (160) | 2.28 (163) | 0.99 (169) | 0.65 (174) | 0.74 (193) | 19 (head) | 0.12 | 4.2 | 1.18 |
| head | 34 | pass | 11.35 | 4.50 (210) | 2.91 (207) | 1.16 (198) | 0.82 (219) | 0.73 (191) | 15 (head) | 0.22 | 3.7 | 1.48 |
| feet | 4 | pass | 0.46 | 0.33 (15) | 0.19 (14) | 0.08 (14) | 0.08 (21) | 0.09 (23) | 6 (leg_l) | 0.84 | 1.9 | 1.50 |
| feet | 8.5 | pass | 1.39 | 1.05 (49) | 0.62 (44) | 0.29 (49) | 0.22 (60) | 0.21 (54) | 20 (pelvis) | 0.44 | 3.5 | 1.22 |
| feet | 14 | pass | 3.52 | 2.02 (94) | 1.20 (85) | 0.50 (86) | 0.37 (100) | 0.33 (86) | 23 (pelvis) | 0.21 | 4.1 | 1.28 |
| feet | 20 | pass | 6.16 | 2.87 (134) | 1.73 (123) | 0.72 (123) | 0.51 (136) | 0.47 (122) | 24 (leg_r) | 0.26 | 4.3 | 0.93 |
| feet | 26 | pass | 8.81 | 3.77 (175) | 2.27 (162) | 0.94 (160) | 0.67 (178) | 0.61 (159) | 20 (leg_r) | 0.17 | 4.2 | 1.10 |
| feet | 34 | pass | 10.94 | 4.14 (193) | 2.92 (208) | 1.22 (208) | 0.80 (215) | 0.80 (209) | 18 (pelvis) | 0.23 | 3.8 | 1.23 |
| front | 4 | pass | 1.40 | 0.45 (21) | 0.37 (26) | 0.16 (27) | 0.11 (29) | 0.10 (27) | 2 (head) | 0.88 | 1.6 | 0.17 |
| front | 8.5 | pass | 3.32 | 1.16 (54) | 0.86 (61) | 0.37 (63) | 0.24 (64) | 0.24 (63) | 5 (head) | 0.72 | 2.9 | 0.35 |
| front | 14 | pass | 5.46 | 1.94 (90) | 1.39 (99) | 0.60 (102) | 0.39 (103) | 0.39 (102) | 7 (head) | 0.21 | 3.8 | 0.17 |
| front | 20 | pass | 7.78 | 2.81 (131) | 1.97 (140) | 0.83 (141) | 0.54 (144) | 0.55 (144) | 7 (head) | 0.20 | 4.0 | 0.12 |
| front | 26 | pass | 9.99 | 3.74 (174) | 2.48 (177) | 1.04 (177) | 0.68 (182) | 0.69 (180) | 7 (head) | 0.32 | 4.1 | 0.12 |
| front | 34 | pass | 12.59 | 4.68 (218) | 3.15 (224) | 1.32 (225) | 0.85 (227) | 0.88 (228) | 6 (head) | 0.45 | 4.0 | 0.12 |
| back | 4 | pass | 1.37 | 0.45 (21) | 0.38 (27) | 0.16 (27) | 0.11 (29) | 0.10 (27) | 2 (head) | 0.86 | 1.6 | 0.27 |

What the table says:

1. **Every row passes**, up to 34 m/s, the top speed of the launchers of
   `docs/RANGE.md`. No tet inverts, the depth is 0, and no row gains
   energy.
2. **The push of the wall goes up with the speed in a straight line:**
   0.5 to 1.4 kN at 4 m/s, 1.3 to 3.3 kN at 8.5 m/s, 3.3 to 5.5 kN at
   14 m/s, 6.2 to 7.8 kN at 20 m/s, 11 to 12.6 kN at 34 m/s. The flat
   leads (front, back) push hardest. The barriers of `docs/RANGE.md` need
   0.5 to 3.8 kN (design values). On the real solver Jelly reaches that
   between 4 and 10 m/s, far under the launch speeds of 14 to 34 m/s.
3. **From 14 m/s up, every part takes the same load in g** (86 to 105 g at
   14 m/s, about 210 g at 34 m/s). The whole body stops inside one
   rendered frame, so the mean over a frame is the momentum of the part
   over 1/60 s. To tell a square hit from a crooked one at these speeds,
   read the substep peak or the crush, not the frame mean.
4. **The crush of Jelly stops near 20 to 24 J/kg.** It does not go up above
   14 m/s. Jelly is so soft that a part that is pressed almost flat holds
   no more elastic energy than that. The bare limits of `docs/RANGE.md`
   (55 to 95 J/kg, design values) are out of reach for Jelly at any speed.
   The crush does tell which part hit: 16 to 23 J/kg on the head with the
   head first, against 6 to 8 J/kg on the head with the hand first.
5. **Jelly is pressed very flat:** the volume falls to 0.08 to 0.3 of rest
   from 14 m/s up, and comes back. The shape is back in 0.1 to 0.4 s after
   a flat hit and in 1 to 2 s after a hit with one end first.

## 7. Item G: the launch range (reported apart from the gate)

**State: the wall hit and the part loads are in section 6. The landing,
the flight and the prop with the guards are owed (they run after the wall
hits). The readings below are the first runs without a guard (Jelly, one
run each, untimed, `runs/m1/range_smoke_*.json`).**

Free flight for 2 s (no gravity, squash 0.8, spin 6 rad/s), against the
run at 0 m/s in the world frame:

| Mean speed | Moving frame: shape difference | Moving frame: checks | World frame |
|---|---|---|---|
| 0 m/s | 0.44 mm | pass | the reference |
| 20 m/s | 5.7 mm | pass | **fails**: inverted tets from frame 9, shape difference 0.74 m |
| 50 m/s | 5.7 mm | pass | **fails**: inverted tets from frame 0, shape difference 0.53 m |

The moving frame carries a flight of 50 m/s. The world frame does not
carry 20 m/s. The frame time of the flight is not measured yet.

Landing: one trial run, feet first, 10 m/s along the floor and 3 m/s into
it: **fails** (depth 10 mm against 5, 1 inverted tet at the touch,
`I_self` up to 5). The first thing that breaks is the depth at the feet
(cause 1 of section 4). The pairs with 30 m/s along the floor are not run.
No pair passes yet, so `body_speed_max_mps` for the landing has no value.

Next: the ladder `--along 10 30 --into 3 6 10` and the flight with the
guards, both presets (queue 8).
