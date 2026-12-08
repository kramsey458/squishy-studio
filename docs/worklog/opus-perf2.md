# Worklog: the sim's speed in long flights and crashes (`perf2`)

The order: in long flights the sim cost 25 to 57 ms in some ticks, so it ran at 0.55 to 0.9 of
real time. The player saw slow motion in the best part of the game (the Viaduct and the Field).
Make the long flight run at real time in Chrome on the studio PC, with margin. Then the widening:
each stage and the Field, also with pieces and a detached limb, worst case first.

Result in short: on the page, the Field flight after the launch now runs at 0.94 to 1.01 of real
time in each second (main: down to 0.70 for 2 s). Crashes with detached limbs are 20 to 40 %
cheaper. **Not repaired: the launch itself (the first 0.33 s) runs at 0.44 to 0.86 of real time in
both builds, and the Viaduct's hit on the slabs ran at 0.87 for 1 s in both builds under today's
PC load.** The launch's cost is part of the launch physics (see "The launch's ring-out").

## Method

- The worker's Python in Pyodide in real Chrome (the bench in the scratch folder: the same build of
  Pyodide as the page, one case at a time, the tick timed around `step_tick_bundle` and
  `encode_snapshot`). Main and `perf2` ran in the same session, case after case, so the PC load is
  the same for both. Other programs used about 3 of the 8 cores, so a time in one run can differ
  by 25 % from the next run. Only the paired numbers count.
- The real page: `tests/e2e/perf_check.py`, the live build (main) and the `perf2` build, one after
  the other.
- The flight's physics: 51 shots in native Python (Field and Viaduct at 4 pulls and 4 angles, all
  stages clear and hard, the KO and pop cases). Main, main with the pull 1e-7 higher (the
  "nudge", to see the chaos that is already there), and `perf2`.
- The worker catches up only 2 ticks, so each tick over 16.7 ms shows as slow motion.

## Where the time goes (main, Pyodide)

- One soft-body step costs 1.3 to 1.5 ms. The largest lines: the stacked matrix 0.15 ms, the goal
  shape product 0.13 ms, the flight pose 0.09 ms, the SVD 0.07 ms, the end contacts 0.06 ms.
- A Viaduct flight: the soft body 74 %, the air and the tick start 10 %, the foam shell 6 %, the
  flight pose 5 %, the slabs 5 %.
- A tick is 5 substeps. Each substep runs 1 to 8 soft-body steps (the split).
- **The launch's ring-out:** 30 to 35 soft-body steps a tick for about 20 ticks, about 30 ms a
  tick. This is the slowest second of each flight.
- **The Field in mid-flight:** Boop grazes the lane's side wall (z = 0.8 m) at 0.5 to 2 m/s. The
  split came from his flight speed (25 m/s), so each graze took 3 to 4 steps a substep. This was
  main's worst window after the launch.
- **Crashes:** a skid along the floor at 25 m/s took 4 steps a substep. Each detached limb took up
  to 4 steps a substep too (about 20 limb steps a tick at 0.45 ms each), from a split with no
  direction (lead 3).

## The repairs

1. `range_world.substep_split`: the floor and the side walls give a split only when Boop closes on
   them at 6 m/s or more (`PLANE_SLIDE_MPS`). A slide or a graze gives no split. A landing or a hit
   on the wall still splits as before.
2. `range_hurt.DetachedLimb`: the split comes from the limb's own deformation speed and from the
   speed toward each near plane, not from its flight speed. Near a piece or a bouncer it is the
   full speed as before.
3. A calm limb steps once in two substeps with the double time step. The last substep of each tick
   always steps, so the drawn limb is never one substep late.
4. A limb at rest on the floor for 0.5 s sleeps. It wakes when the room changes.
5. `range_pieces._foam_shell` skips a foam piece that is above or below the whole body.

`range_levels.py`, `range_hit.py` and the replay are not changed.

## The launch's ring-out (not changed)

The first try also cut the ring-out splits. The Field shot at pull 0.95 then popped 2 parts at
22, 26, 30 and 34 degrees, and main does not pop at these. The smoothing of the soft body acts once
a step (not scaled by the time step), so the number of steps is part of the material. The
ring-out rule is the same as main. To make the launch real time, one soft-body step must be about
3 times cheaper, or the launch must change (a retune needs the owner's OK). The routes: the GPU solver
of the WebGPU page, or a launch that the worker computes before the player lets go.

## Before and after

Pyodide in Chrome, the same run. Mean ms a tick, the slowest 1 s (mean ms), and the real-time
ratio of the slowest 1 s:

| case | main | perf2 |
|---|---|---|
| Viaduct, cannon 0.85 at 24 degrees | 8.2, 15.3 ms, 1.00 | 7.9, 14.8 ms, 1.00 |
| Field, cannon 0.95 at 30 degrees | 9.5, 16.6 ms, 1.00 | 8.2, 15.4 ms, 1.00 |
| Field after the launch (tick 80 on) | 8.9 ms | 7.1 ms |
| Stages 1 to 5, clear | 1.00 | 1.00 |
| Stage 6, clear (22 slabs) | 0.93 | 0.96 |
| Stage 4, pop | 0.89 | 0.94 |
| Stage 4, pop (2 limbs) | 0.88 | 1.00 |
| Stage 5, KO (4 limbs) | 20.4, 31.4 ms, 0.53 | 15.4, 22.8 ms, 0.73 |
| Stage 3, KO (4 limbs) | 16.9, 26.6 ms, 0.63 | 14.3, 23.0 ms, 0.72 |
| Stage 2, KO (2 limbs) | 21.9, 25.0 ms, 0.67 | 13.1, 22.1 ms, 0.75 |

The slowest second is the launch in each case: ticks 0 to 19 cost 29 to 30 ms in both builds.

The real page (`perf_check.py`): the worker's real-time ratio in each 1 s report of the flight.
The first 2 reports hold the launch. Two pairs of runs, main (the live build) then `perf2`. The
second pair ran under more PC load:

| flight | run | main | perf2 |
|---|---|---|---|
| Field | 1 | 0.56, 1.02 / 0.84, 0.78, 0.89, 1.00, 1.00 | 0.63, 0.95 / 0.99, 1.00, 1.00, 1.00 |
| Field | 2 | 0.45, 0.94 / 0.88, 0.70, 0.72, 0.95, 1.01 | 0.44, 0.94 / 1.00, 0.99, 1.01, 1.00 |
| Viaduct | 2 | 0.78, 0.66 / 1.00, 0.95, 0.86 | 0.72, 0.71 / 1.00, 0.97, 0.87 |
| stage 1 | 1 | 0.83, 0.98 | 0.80, 0.98 |
| stage 1 | 2 | 0.84, 0.85 | 0.86, 0.84 |

The mean over a whole window (the number the order quoted): Field 0.87 and 0.81 (main), 0.93 and
0.90 (`perf2`). Viaduct 0.85 (both). On the page each tick costs about 1.4 times the bench under
this load (the Viaduct cruise: 8 to 10 ms against 6.5 ms), so the Viaduct's hit (9.7 ms mean in
the bench) goes over 16.7 ms in parts. Stage 1's flight is all launch.

The gates in `perf_check.py` read each 1 s report, not the mean:

- `flight_cruise_rt` 0.85: each report after the first 2. Main fails it (Field 0.78 and 0.70),
  `perf2` passes (lowest 0.87, the Viaduct's hit).
- `flight_launch_rt` 0.35: the first 2 reports. Both builds pass (lowest 0.44). It catches a
  regression of the launch only. A pass does not mean real time.
- A flight window that did not run fails the check.

## The same flight

- 51 shots, outcome (result and parts given): the nudge changes 1, `perf2` changes 3, all on the
  Field (pull 0.9 at 34 degrees pop 1 to field, which the nudge also changes. Pull 1.0 at 30
  degrees KO with 4 parts to 3. Pull 1.0 at 34 degrees 4 parts to 5). All Viaduct and stage
  outcomes hold.
- The course at 1 s: `perf2` moves it 3.6 cm at most. The nudge moves it 0.38 m at most.
- The end distance on the Field: median change 0.05 m (`perf2`) and 0.70 m (nudge). The nudge
  moves a Field shot by up to 33 m: the Field has bounce and kicker pads every 80 m, and a
  landing a few cm to the side hits a pad or misses it. The largest `perf2` change is a KO at pull
  1.0 and 34 degrees: 212.7 m to 88.0 m. Main with the angle 1e-6 degree higher or lower gives
  226.4 m and 158.7 m, and 3 or 5 parts in place of 4. The pull 1.0 shots need this angle nudge,
  because the pull nudge stops at 1.0. At pull 1.0 and 26 degrees the course at 3 s is the same
  to 2.4 cm, and the end is 100.0 m (main) and 143.0 m (`perf2`).
- Native and Pyodide differ already on main (no BLAS in Pyodide): the Field shot ends at 83.9 m
  native and 96.6 m in Chrome. `perf2` in Chrome ends at 84.0 m.
- Tests: `test_range` 34, `test_range_flight` and `test_web_entry` 19, `test_range_hit` 13,
  `test_range_hurt` and the new `test_range_speed` 10. All pass.

## The leads

- Lead 1 (stage 3's bell pumps vertices to 44 m/s, 25 steps a tick): not seen. 80 stage 3 shots
  (2 kits, sling and cannon, 5 pulls, 4 angles, 8 s each, native): the slowest tail was 12.5 ms,
  the tail split at most 6 and 2 on average, the fastest vertex at the end 11.7 m/s.
- Lead 2 (collapsed vertices of a detached limb): true. 101 live seam vertices keep dead
  neighbours, with an error of about 23 m. A repair cut 3 % and moved torn flights by 2 to 6 cm
  and changed KO counts, so it is not in this branch. It needs its own change and its own sweep.
- Lead 3 (the limb split with no direction): true, repaired (repairs 2 and 3).

## Not proved

- Other PCs and other Chrome builds. All numbers are from the studio PC with other programs on 3
  cores.
- The launch: 0.33 s at 0.44 to 0.86 of real time on the page, the same as main.
- The Viaduct's hit second: 0.87 in both builds under load. It is real time in the bench. Not
  repaired: its cost is the hit on the slabs, near `range_hit.py`'s rules.
- The gates rest on 2 pairs of runs (1 pair for the Viaduct). The cruise gate has 0.02 of margin
  at the Viaduct's hit under this load.
- The pull 1.0 KO shots on the Field (limbs torn at the launch): their end point moves a lot (see
  above). Their outcome holds.
