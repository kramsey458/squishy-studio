# Worklog: the compiled soft-body core (branch `core`)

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
- Part 2 (this commit, work in progress): the cluster stage after the SVD (rotations with the
  sign fix, plastic flow and recovery, the shape targets M, the bones, the spin sums) and the
  torn limb's step (`limb_pre`, `limb_post`). `perf_check.py` has a stage 5 knock-out flight
  (`s5_ko_flight`) and reports whether the core loaded.

## The proof so far

- `tests/server/test_soft_core.py` (6 tests pass): each kernel gives the bits of its NumPy lines
  (sums in NumPy's order); the page build gives the bits of the native build (Node); the old
  and the new step side by side on recorded states of a stage 5 knock-out, torn limbs included
  (natively only within a tolerance, because native NumPy uses BLAS, which sums in another
  order); the same pull gives the same flight result, reason, parts and distance.
- In Chrome (Pyodide), the core and the NumPy path give the same position sums to the last bit,
  torn limbs included, for the stage 5 and stage 3 knock-outs and the stage 1 sling.
- The server suite on part 1: 389 pass. The 2 failures also fail on main (the Rubber recovery
  time 1.833 s > 1.5 s, and the soak tick count, which is a timing test). With the native core
  on (`SOFTCORE=native`) one more test fails: the nail hang (gate H1). The cause is in the
  test, not the physics: the vertex it nails has an exact mirror-image twin (vertices 1713
  and 1827), and one rounding step picks the other side. The limb targets are not mirrored,
  so two nails rip. All 6 seeds give the same result. The default suite mode (NumPy) passes.
- The suite on part 2 was stopped at 36 % (no failure until then) for the account move.

## The numbers so far

Chrome bench on the same recorded runs (NumPy path -> core, part 2):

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
gate failed (12.1 ms, gate 1.5 frames). This is not yet compared with main.

## Half done

Part 3, the hurt path (designed, not written):

- `crumple` kernel: the crumple matrices of the hurt parts in M (range_hurt `crumple`). Pack
  the entries (part, cluster, matrix, kink) when `rebuild_ops` runs. Gather and scatter
  `extra_crumple` per part around the call.
- `tear` kernel: `apply_pre_shape` for one tearing limb after its first substep (the substep
  with the kick stays in NumPy). The two cluster centres as sparse row sums of
  `Wm_norm_T_alive`, the four seam means, the scalar lines in float64 as Python does them,
  the tether push, the trunk reaction and the necking. Cache `m_eff_l`, `m_ts` and the seam
  indices for each limb.
- Wire the existing `collapse` kernel into `collapse_detached`.

## Next step

1. Write part 3, add its cases to `test_soft_core.py`, rebuild, and prove it bit for bit in
   the Chrome bench (scratch bench `pyb`: the NumPy tree against the core tree).
2. Run the server suite in both modes on a frozen copy, then commit.
3. Measure on the page with `perf_check.py` against main's build under the same conditions
   (no other run): the launch windows, the stage 5 knock-out, Viaduct, Field, the load time,
   and the Range-open gate. Raise `flight_launch_rt` (now 0.35) to what the core holds.
4. If the knock-out launch is still under real time, the next parts are the per-tick work
   outside the soft step (about 4 ms a tick at the launch) and the objects and goal blocks.
5. Remove the scratch worktrees `main_wt` and `p2_wt` (`git worktree remove --force`).
