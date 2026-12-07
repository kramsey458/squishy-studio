# Changes to the vendored NeDO source

Source: `github.com/zhojyu/nedo` at commit
`d8584335350e9171096d852378e55f47f60b82b8` (short `d858433`), Apache-2.0.
The files were written with `git archive` of that commit. There is no nested
`.git` folder.

## Files left out

| Path | Reason |
|---|---|
| `assets/teaser.jpg` | A picture for the upstream README. The game does not use it. The link to it in `README.md` is therefore broken here. |

The example data (`nedo-examples`, a separate download) and the paper are not
part of the upstream repository and are not vendored.

## Files added

| Path | Reason |
|---|---|
| `PATCHES.md` | This list. |

## Files changed

| Path | Change | Reason |
|---|---|---|
| `nedo/nn/fused.py` | `fused_finish` takes the floor of the log step scale as a run-time argument `MIN_LS` in place of the constant `MIN_LOG_SCALE`. `FusedOptimizer` keeps the network as `self.source` and passes `source.min_log_scale` (default -20.0). | See "Step-scale floor" below. |
| `nedo/nn/network.py` | `LearnedOptimizer` has the class attribute `min_log_scale = MIN_LOG_SCALE`, and `forward` clamps with it. | The same floor for the reference (not fused) path. |
| `nedo/solver/graph.py` | (1) `_maybe_finish` compares the iteration count with `status[_LIMIT]` and no longer takes `total_iters`. (2) `load_controls` calls `energy.load_controls(control)` when the energy has that method. (3) `prepare` takes the inertial position from `energy.predict(positions, velocity)` and the predictor target from `energy.predictor_target(inertial)` when the energy has those methods. (4) The predictor loop takes the cap of its rounds from `dat.predictor_rounds` and goes on while `dat.again[0]` is set, when the DAT has those attributes (`_predictor_advance` has one more argument). Without them: 8 rounds and the rule of upstream. | See "Live values" below (M1). (4): see "Predictor rounds" below. |
| `nedo/solver/solver.py` | `Solver.prepare` (the host path) uses the same two hooks as `prepare` of the graph, and the same cap and "again" flag of the predictor loop. | The host path and the graph must prepare a step the same way. |
| `nedo/collision/hash_kernels.py` | `grid_keys_histogram`, `_nearby_ranges` and `query_contacts` take the logarithm of the table side as the last argument `L` (default 6: the 64^3 table of upstream) in place of the constants 63, 64 and 4096. New kernel `grid_scatter`. | See "Grid build" below (M1, attempt 4 on the frame time). |
| `nedo/collision/hash.py` | `_build_grid` takes `log_side` and `scatter` (defaults: upstream). A `GridQuery` reads them from the attributes `grid_log_side` and `grid_scatter` of its detector, when the detector has them. | The same. |

Every other file is byte-identical to the pinned commit. With the default
value (-20.0) the two files of the step-scale floor compute the same numbers
as upstream, and the two solver files do so with every energy of the
release (no released energy has the hook methods, and the limit of a step
equals the count at capture time when nothing changes it): the golden
rollout runs with the upstream floor and still reproduces
(`tests/physics/test_golden.py`). Checkpoint `checkpoints/2026-12-05.pt` has
sha256 `2be06733c735120e89ad008b1a79e216290a3026db9b83d5cb6389e06b3c498f`.

### Step-scale floor (2026-12-06, M0 step 2)

The optimizer multiplies its direction by a global step scale, and it changes
the logarithm of that scale by -3 to +1 in each iteration. Upstream stops the
fall at `exp(-20)` m = 2.1e-9 m. Positions are float32: near 1 m their
resolution is 1.2e-7 m. At the upstream floor an update changes no position.
The optimizer then sees `last_update = 0` and an unchanged gradient, and it
keeps the scale at the floor. The body moves only by its inertia: the elastic
and contact forces do nothing until a hard contact changes the gradient
pattern.

Measured on Boop (Rubber, wall hit at 8.5 m/s, dt 1/300 s, K = 120): the
scale reached the floor in flight, stayed there for 16 frames after the wall,
the surface crossed itself (3,885 crossing triangle pairs) and the body blew
up. K = 15 to 60 does not reach the UPSTREAM floor (2.1e-9 m), so upstream's
own examples do not show it. With a floor of 1e-6 m the same run has no
crossing pair. The game sets the floor through `SimSettings.step_scale_floor`
(default 1e-6 m, `None` for upstream).

What the game's floor is and is not (review of step 2, S4):

- **The floor of 1e-6 m binds in every T1 and T3 run of the search**: the
  smallest step scale after a frame is 1.00e-6 m in each of them, in flight
  and at rest. So the floor is part of the solver that the game runs, not a
  guard that stays out of the way. The reference rollouts have the same
  floor, so the convergence gate cannot see a bias from it. The check that
  can is `python scripts/m0_measure.py floor`: one frame at `K_ref` with the
  floor against the upstream floor on every sampled state of T1 and T3 (limit
  0.3 mm RMS), and the kinetic energy of a body at rest must not grow.
- 1e-6 m is 8 times the float32 resolution at 1 m for the SCALE. An update is
  the scale times a direction (`tanh`, `fused.py`). An update whose direction
  is below about 0.12 still rounds to zero at 1 m, so a milder form of the
  dead floor is possible there.
- The floor is a kernel argument of the captured graph. It is read when the
  graph is captured: a change after the capture has no effect (as fact 7 of
  the specification says of every setting). It is a run-time value only in
  the sense that it is not a compile-time constant.

### Live values (2026-12-06, M1)

The release freezes every Python scalar when the CUDA graph is captured
(specification, facts 7 and 8). The game needs gravity, damping, the
material and the number of iterations to change in play with no new graph.
Three small changes make room for that. They add no behaviour of their own.

- **The limit of a step (fact 8).** The loop of the graph reads its limit
  from the status buffer, but `_maybe_finish`, the kernel that commits the
  step, compared the count with the number of iterations at capture time. A
  step with another limit ran and was never committed. It now compares with
  `status[_LIMIT]`, the limit of that step. Test:
  `tests/physics/test_game_energy.py::test_two_iteration_limits_through_one_graph`
  (limits 18, 10 and 25 through a graph captured at 10; every substep is
  committed).
- **Buffers of the energy.** `IterationGraph.load_controls` runs before each
  substep. It now also calls `energy.load_controls(control)` when the energy
  has that method. `physics/game_energy.py` copies its row of the substep
  there (the room and the targets in the moving frame).
- **The start of a step.** `prepare` computed the inertial position with a
  frozen damping factor and moved the predictor target down by a frozen
  `gravity * dt^2` along -Y. Both now come from the energy when it has
  `predict` and `predictor_target` (live damping, and gravity as a live
  vector: item 7a of section 7). The same in `Solver.prepare`.

### Grid build (2026-12-07, M1)

Each self-contact refresh builds two hash grids (triangles and edges). The
build of upstream clears a table of 64^3 counters, takes a prefix sum over
it, and puts the primitives in cell order with a stable sort. Measured on
Boop at a wall hit (`scripts/m1_refresh.py`): the build is about two thirds
of a refresh, and the sort of the 4,578 edge keys alone is one half of the
grid query of the edges.

- **The table side.** The table wraps, and the narrow phase tests the true
  distance, so a smaller table drops no pair: it can only add candidates
  when the body is longer than the table (side times the cell, about 1 m at
  32 cells). `L` is a compile-time constant of the three kernels.
- **The scatter.** `grid_scatter` gives each primitive a place in the range
  of its cell with one atomic decrement of the end of that range (the
  inclusive prefix sum). After the kernel the same buffer holds the start of
  each range, which is the offsets table of upstream. The primitives of one
  cell are in no fixed order. The pairs are the same sets: only their order
  in a row changes. A row limit (`vt_buffer_size`, `ee_buffer_size`) would
  cut a row by that order, so a query with a row limit keeps the stable
  sort.

With the defaults every query is the one of upstream. The game sets the two
values through `SimSettings.grid_side` and `grid_sort` (`physics/sim.py`).
`tests/physics/test_grid_build.py` compares the pair sets of every build.

The game's energies themselves are not in this folder:
`physics/game_energy.py` (it uses `contact_potential`, `friction_work`, the
pair tests of the self-contact kernels and `_tet_kinematics` from here).

To check: `python scripts/verify_vendor.py`. It compares every file here with
`requirements/nedo-vendor.sha256`, the sha256 list of the pinned commit. That
list was written from a clone of upstream, not from this folder. A file
changed on purpose goes in the table above and in `PATCHED` in that script.

## Predictor rounds

The predictor of a substep projects the body toward its inertial target in
rounds. Upstream stops after 8 rounds, or sooner when no vertex is at the DAT
radius. A vertex that a dividing plane cut (a contact pair, or a tet of the
game's truncation) could go on from its new place in a next round, but
upstream does not ask for one. In a frame at rest a body then loses speed
above about 14 m/s (docs/M1_RESULTS.md, section 4.2).

The game's truncation (`physics/game_dat.py`, `GameDAT`) has two attributes
that the loop reads: `predictor_rounds` (the cap) and `again` (an int32
tensor of one element that the projection sets when a cut vertex moved by 25%
of the DAT radius or more). A DAT without them, such as the `DAT` of
upstream, gives the loop of upstream: the same rounds, the same numbers.
