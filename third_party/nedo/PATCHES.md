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

Every other file is byte-identical to the pinned commit. With the default
value (-20.0) the two changed files compute the same numbers as upstream: the
golden rollout runs with the upstream floor and still reproduces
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

To check: `python scripts/verify_vendor.py`. It compares every file here with
`requirements/nedo-vendor.sha256`, the sha256 list of the pinned commit. That
list was written from a clone of upstream, not from this folder. A file
changed on purpose goes in the table above and in `PATCHED` in that script.
