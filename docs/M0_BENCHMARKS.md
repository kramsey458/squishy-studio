# M0 benchmarks: Boop on the released NeDO solver

Milestone 0, step 2 (build specification, sections 10, 11, 12 and 13).
Measured 2026-12-06 and 2026-12-07 (UTC). Owner: Fable. Work log:
`docs/worklog/fable-m0.md`. Every number here is read from a result file
under `runs/` (not tracked) by `scripts/m0_report.py` or `scripts/m0_measure.py`.

## Status: complete. The M0 gate passes with Jelly and Gummy (ruling below)

> **Ruling of the orchestrator, 2026-12-06 22:10, after a cross-model review.** This ruling decides where it differs from the text below.
>
> 1. The `m0-4` confirmation runs count as a failed attempt. The warm-up of tool `m0-5` is attempt 3 of 4 on `sim_p99`. A session of another model checked the code and the per-frame data and ran three grids of its own (`rev_confirm`, `rev_ctimes`, `rev_ctimes2`). Its verdict: the warm-up is a fix of the measurement. No timed frame is left out, the start effect is in the `m0-4` runs as described (1.47 times at frame 0, 1.02 times at frame 28), and it is absent in every run that starts on a warm GPU.
> 2. **The M0 gate passes with two presets: Jelly (K 10, no damping) and Gummy (K 10, damping 1 /s).** Each passes every gate in every clean run of both sessions. Worst T3 `sim_p99`: Jelly 9.08 to 9.94 ms, Gummy 7.85 to 8.53 ms.
> 3. **Rubber (K 15, damping 1 /s) is not valid at 10 ms.** Two clean readings are over the limit (10.01 ms and 10.03 ms), and the mean of 11 clean runs is 9.72 ms. The worst run decides. One attempt is left on `sim_p99`. Rubber returns if a cheaper frame puts it under 10 ms in three runs.
> 4. **Dough has no valid setting and is removed**, by the rule of the specification. It returns only if a later setting passes the same gates.
> 5. For M1, from the review. The server must not let the solver rest: at a 60 Hz pace with resting frames the GPU clocks down and a frame costs 37 to 40 percent more, and the first wall hit after a rest of 1.1 s costs 14.5 to 17.2 ms. The speed cap must be a measured one: 8.5 m/s until a higher speed passes T3. The throw at 0.85 times the formula speed fails hard (depth 250 mm, `I_self` 571 to 781), so the formula is not a limit to trust.
> 6. One small difference: the status table cites 0.39 mm for the floor check, and the file on disk holds the second run, 0.43 mm. Section 4.1 names both.

**Two presets pass every gate of section 11 in every clean run, at the M0
limit of 10 ms: Jelly and Gummy. Rubber is not valid at 10 ms (two clean
readings over the limit: 10.01 and 10.03 ms). Dough has no valid setting and
is removed.** No fallback is taken. Three of four attempts on the gate
`sim_p99` are used: the first three confirmation runs (tool `m0-4`, mode
`full`) failed it on every candidate and count as a failed attempt, and the
warm-up of the timed pass (tool `m0-5`) is attempt 3. The cross-model review
(three grids of its own) found that the warm-up is a fix of the
measurement. Both sets of runs are in section 8.3.

Two kinds of numbers are in this document:

- **Search evidence** (sections 3 to 7, and the first tables of sections 10
  and 11; tool version `m0-3`). These runs found where the valid settings
  are. The review of step 2 then found two measurement gaps, and both are
  fixed in code (section 1, "What changed after the review").
- **Final-path results** (tool versions `m0-4` and `m0-5`, references `r3`,
  every frame time on a quiet GPU): sections 8 to 11. Every number of the
  chosen settings comes from them.

| Item | State |
|---|---|
| Tools and tests | **144 passed** on the GPU with the final code (2026-12-07 05:36 UTC). `verify_vendor.py`: clean. |
| `K_ref` | 60 at dt 1/300 s, verified at 120. Three cases need more: 120 (Dough T3, Jelly T2 with damping) and 240 (Rubber T3 with damping). |
| Time step, radius, frame rule | dt = 1/300 s (the only one that passes). r_q = 20 mm. Frame rule `"mean"`. |
| Chosen settings | Jelly K = 10. Gummy K = 10 with a damping of 1 /s (section 9). Rubber K = 15 with a damping of 1 /s is the candidate that returns if attempt 4 puts it under 10 ms in three runs. |
| `sim_p99`, worst test of the worst of three runs of this session | Jelly 9.38 ms, Gummy 8.51 ms. Over both sessions: Jelly up to 9.94 ms, Gummy up to 8.53 ms. Rubber 9.83 ms here, and 10.01 and 10.03 ms in two other clean readings: not valid. |
| `K_burst` | Jelly 18, Gummy 22 (Rubber 25, if it returns). |
| World-frame T3 (review S2) | Passes every gate on the three presets. |
| Floor check (review S4) | T1 passes. T3 fails on 1 of 78 states (0.39 mm in the first run and 0.43 mm in the second, against 0.3 mm). It stays recorded as failed, and the limit stays. The diagnostic shows that the upstream floor is the side that is not converged there (section 4.1). |
| Literal throw at 0.85 x formula `v_max` | Fails on every preset (39 to 50 m/s), section 11. Ruling: the speed cap is 8.5 m/s until M1 measures a higher speed that passes T3. |
| Fallbacks taken | None. |

## 1. Machine, load and method

- GPU: NVIDIA GeForce RTX 4080 SUPER, 16 GB. WSL2, Ubuntu, Python 3.14,
  the authors' pinned environment (`requirements/lock-authors.txt`).
- Solver: `third_party/nedo` at upstream commit `d858433`, with one patch
  (the step-scale floor, section 4). `python scripts/verify_vendor.py`:
  54 upstream files, 1 left out, 2 patched, clean.
- Mesh: `assets/boop/boop.npz` through `load_boop()`: 3,004 vertices, 12,660
  tets, 3,052 surface triangles, 0.40 m tall, 5.76 kg at 1000 kg/m3.
- Presets (section 9): Jelly 25 kPa, Gummy 80 kPa, Rubber 200 kPa, Dough
  400 kPa. Density 1000 kg/m3, Poisson ratio 0.4, friction 0.6.

**Another program loaded the GPU during the whole session.** A game ran on
the same GPU from the first run to the last: 20 to 100% utilisation and 6.8
to 11.8 GB of GPU memory, by `nvidia-smi` before each run. Each result file
holds the `nvidia-smi` line before the run (`gpu_before`), and each timed run
holds the load of the GPU and of the host CPU just before and after its timed
frames (`load_before`, `load_after`) and the mark `timing_clean`. The limits
of a quiet moment are: GPU utilisation of other programs at most 35%, their
GPU memory at most 4,300 MiB, host CPU at most 50%. Section 2 rule 8 of the
specification applies to every frame time in this document: the column
"quiet GPU" says whether the moment was quiet, and section 12 gives the
command that takes the frame times again.

What depends on the load and what does not:

- Depth, `I_self`, the one-frame error, the statistics, `K_ref`, buffer
  peaks and primitive extents are results of the arithmetic. The load of the
  GPU does not change them.
- Frame times (`sim_p99`, the profile, the recapture time, `K_burst`) do.
  Another program on the GPU can only make them longer.

### How a setting is measured (`physics/bench.py`)

One run is one setting on one test. The modes:

| Mode | What it measures |
|---|---|
| `gates` | The reference (`K_ref`, verified), the pass with a check after every substep (depth, `I_self`, inverted tets, speed), the one-frame error, the statistics. Every gate but the frame time. |
| `timing` | The frame time only: buffers reserved at 2 x the peak of an untimed pass, the scene repeated until at least 600 frames are timed. |
| `full` | Both. |
| `physics` | The pass with a check after every substep only (no reference, no timing). |

A setting is **valid** when T1, T2 and T3 each pass all of these
(`bench.GATES`, never tuned):

1. formula `v_max` >= 10 m/s, and T3 launched at 8.5 m/s holds its launch
   speed over the first frame (0.97 x or more);
2. `I_self` = 0 and `depth` < 5 mm after **every substep** (not only at frame
   ends);
3. the convergence gate: `K_ref` converged and verified at `2 * K_ref` on
   every sampled state; one-frame error at most 3 mm RMS on each of at least
   200 states over T1 to T3 (70 spread states a test, plus the impact frames,
   plus every frame of the first contact episode); on T1 the first bounce
   height, the wobble decay time and the resting height within 20% of the
   reference;
4. `sim_p99` at most 10 ms: the WORST of the three tests, never pooled;
5. no NaN and no step-size divergence (section 4.2 for the rule).

The reference of a candidate has the candidate's physics, query radius and
frame rule, at dt = 1/300 s and K = `K_ref`. Pass rules of the real tests that a passive
proxy cannot stand for (T2 recovery, T3 bounce count, inverted tets, volume)
are recorded in each result (`test_checks`) and do not decide `valid`.

### What changed after the review of step 2 (tool version `m0-4`)

| Item | Before (the search, `m0-3`) | Now (`m0-4`) |
|---|---|---|
| When the solver's frame is chosen (review M1) | On each call of `Sim.step`: the pass with a check after every substep chose it 5 times a frame, the timed pass, the one-frame measurement, the reference rollouts and play once a frame. Depth, `I_self`, the statistics and the buffer peaks came from a path that is not the one that is timed and played. | Only at the start of a rendered frame, on every path (`physics/frame.py`, `MovingFrame.schedule`). `step(5)` and five `step(1)` choose the frame at the same substeps: `tests/physics/test_frame.py` (no GPU) and `test_substep_calls_and_frame_calls_choose_the_same_frame` (GPU, owed). |
| The states of the one-frame error (review M2) | 70 spread states with a fixed seed, plus the 4 frames of the largest velocity change and the deepest frame. In T3 the spread sample left out states 12, 15, 16 and 19, and the first wall hit spans states 13 to 19: its middle was never measured. | The same, plus every frame of the first contact episode, from the frame before the first contact to 10 frames after it (`reference.first_contact_frames`): the wall hit of T3, the floor impact of T1, the touch-down of the plate in T2. About 80 states a test. The gate sees more, never less. |
| The speed of the frame (review S1) | No limit. | Capped at (cull radius - contact radius) / dt = 14.4 m/s at dt 1/300 s, so the frame cannot move a touching vertex out of the collider query (section 4.4). |
| The reference of a frame rule (review S2) | - | The frame rule is part of the key of a reference, so `K_ref` is verified with the rule of the candidate. |
| The step-size rule (review S3) | Section 4.2, first form. | Two more clauses (section 4.2). |
| Reference version | `r2` | `r3`: every reference is made again. |

Tool version `m0-5` (2026-12-07) changes one thing more: the timed pass runs
60 frames that are not timed between its load reading and its first timed
frame (section 8.3). The results of `frame`, `final`, `times`, `ctimes` and
the first `confirm` are `m0-4`; the second `confirm`, `world`, `spin`,
`burst`, `t0` and `literal` are `m0-5`. In mode `timing` the two versions
measure the same (start ratio 1.00 to 1.03 with `m0-4`).

A result of the search has other limits in its file (`limits`) than the
current ones, so a summary of today's tools does not count it as valid
("old limits"). The tables of sections 6 and 7 were written before that and
show the gates as the search measured them.

## 2. Scenes: passive proxies of T0 to T3 (`physics/scenes.py`)

| Test | Proxy |
|---|---|
| T0 | Boop upright, no pose springs, dropped 0.8 m onto the floor, 3 s. |
| T1 | Boop lying on the back, dropped 1 m, 3 s. |
| T2 | Boop lying on the back, a plate comes down, holds, and lifts. The squash is the one at which the plate carries 10 buddy masses (565 N), measured for each preset at K = 60 (`scripts/m0_measure.py squash`): Jelly 0.59, Gummy 0.43, Rubber 0.30, Dough 0.23 of the lying body's height. |
| T3 | Boop thrown at **8.5 m/s** (0.85 x the 10 m/s target, for every candidate) inside a closed room of six collider parts: wall hits, floor hits, rest. |

T1 and T2 start lying because an upright Boop falls over, and the fall is
chaotic: at K = 60 against K = 120 the first bounce of the lying drop agrees
to 5 digits, and that of the upright drop differs by 3.6% (`runs/m0/chaos.json`).
The wobble of the lying drop ends after 0.42 s, so 3 s are enough for the
reference to come to rest.

## 3. `K_ref`

`K_ref` = **60** at dt = 1/300 s, on T1, T2 and T3, at every query radius and
on every preset that was measured, with one exception: Dough T3 at r_q 10 mm
has `K_ref` = 120 (verified at 240, 0.029 mm). Each `K_ref` is verified at
`2 * K_ref` on 70 to 72 states of each test with the impact frames among
them. The largest change of a one-frame result between K = 60 and K = 120
(limit 0.3 mm RMS):

| Preset | T1 | T2 | T3 |
|---|---|---|---|
| Jelly | 0.005 mm | 0.009 mm | 0.166 mm |
| Gummy | 0.043 mm | 0.015 mm | 0.152 mm |
| Rubber | 0.067 mm | 0.002 mm | 0.091 mm |
| Dough | 0.105 mm | 0.027 mm | `K_ref` 120: 0.029 mm |

That table is search evidence. On the final path (references `r3`, 77 to
81 states for each test with the whole first contact episode, the frame rule
`"mean"`, r_q 20 mm) `K_ref` is 60 and verified at 120 for every preset and
test with no damping but Dough T3 (120). With a damping of 1 /s three cases
need more: Jelly T2 (120), Dough T3 (120) and Rubber T3 (240).

## 4. Feasibility: what had to change before any setting could pass

The first runs on Boop (grids `look`, `feasible`) failed T3 on every setting:
Jelly and Gummy crossed themselves at every K, and K = 120 blew up on three
presets. Three causes were found and removed. None of them is a tuning of a
gate.

### 4.1 The step scale had a dead floor (vendor patch)

The optimizer of the release keeps one global step scale and clamps its
logarithm at -20: 2e-9 m. That is below the resolution of float32 at 1 m
(1.2e-7 m). When the scale reaches the floor no update moves a vertex, the
optimizer gets no answer to its step, and it stays there. With K = 120 this
happened in flight: after the wall the body flew 16 frames with no elastic
force and crossed itself (thousands of crossing pairs, 250 mm depth). More
iterations made it worse.

Change: the floor is a run-time value (`third_party/nedo/PATCHES.md`,
"Step-scale floor"). `SimSettings.step_scale_floor` = 1e-6 m. The golden
scene keeps the upstream floor, and the golden rollouts still reproduce.
After it K = 120 is clean on every preset
(`test_step_scale_floor_keeps_the_optimizer_alive`).

The floor is not a guard that stays out of the way: **it binds in every T1 and
T3 run of the search** (the smallest step scale after a frame is 1.00e-6 m in
each of them, in flight and at rest), so it is part of the solver that the
game runs. The reference has the same floor, so the convergence gate cannot
see a bias from it. The check that can is `scripts/m0_measure.py floor`:
one frame at `K_ref` with the floor against the upstream floor on every
sampled state of Gummy T1 and T3 must agree within 0.3 mm RMS, and the
kinetic energy of the last 0.5 s of T1 at K = 10 must not grow.

**Result of the check (Gummy at the chosen setting, `runs/m0/floor.json`,
two runs):**

| Part | Result |
|---|---|
| T1, 79 states, K = 60 | largest difference 0.004 to 0.005 mm: passes |
| T3, 78 states, K = 60 | 77 states pass. **One state fails: frame 42, 0.39 and 0.43 mm** (the mean over the states is 0.007 mm) |
| Kinetic energy of T1 at rest, K = 10 | 1.8e-4 J, then 9.0e-5 J over the last two quarter seconds: it falls. Passes |

Frame 42 is the landing on the floor after the wall. Which side moves there?
The same state with four floors and three iteration counts, each against
the game's floor at K = 240 (two runs of the same setting differ by
0.026 mm there, from the float atomics):

| Floor | K = 60 | K = 120 | K = 240 |
|---|---|---|---|
| upstream (2.1e-9 m) | **0.384 mm** | 0.038 mm | 0.026 mm |
| 1e-7 m | 0.027 mm | 0.026 mm | 0.026 mm |
| 1e-6 m (the game) | 0.026 mm | 0.028 mm | 0.026 mm |
| 1e-5 m | 0.026 mm | 0.026 mm | 0.025 mm |

Every floor from 1e-7 to 1e-5 m gives the same result at every K. The
upstream floor is the one that still changes with K: it needs K = 120 to get
there. So the check as it was worded fails on this state, and the cause is
the dead floor of upstream at an impact, the fault that the patch removes.
The game's floor does not move a converged result.

### 4.2 The step-size rule

The tools review asked for the rule "largest value of the last 0.5 s above
2 x the median of the run". The data of the search does not support it
(counted by the review of step 2 on all 278 finite result files; "healthy" =
step-scale floor 1e-6 m and every physics gate passed, 198 runs):

| | Healthy runs | The two runs that blew up |
|---|---|---|
| Largest value of the last 0.5 s / median of the run | median 1.45, 90th percentile 2.20, largest 4.46 | 0.7 and 0.5 |
| Median of the last 0.5 s / median of the run | largest 1.49 | - |
| Largest value of the run | 0.0114 m | 2.8e10 m and 1e35 m |

The review's rule fails 37 of the 198 healthy runs and passes both runs that
blew up. It is noise: two runs of one setting (Gummy, K = 10, r_q 10 mm, T1)
give 2.03 and 1.47. (My own count on the 152 healthy runs of `search`,
`refine`, `contact` and `presets`: 35 fail it, largest ratio 3.21, largest
ratio of the medians 1.49.)

The rule in use, confirmed by the orchestrator with two additions from the
review of step 2. A run diverges when:

1. the median of the last 0.5 s is above 2 x the median of the run, or
2. the largest value of the last 0.5 s is above 10 x the median of the run
   (a rise that begins in the last frames, which clause 1 does not see), or
3. the scale rises on 30 frames in a row, or
4. a value is above 0.1 m, or
5. a value is not finite.

On the 278 runs clause 2 flags no run, and the 0.1 m limit flags 5, all of
them runs that fail other gates. Each result still holds the answer of the
tools review's rule (`step_scale.last_max_rule`) and the whole trace
(`step_scale_trace`). The chosen settings pass both rules on T1, T2 and T3.

### 4.3 Folds in the creases of the soft presets (`filter_rings` = 1)

With the floor fixed, Jelly and Gummy still kept 8 to 23 crossing triangle
pairs in T3 at every K, the same count at K = 60 and K = 120: the folds are in
the converged solution. Every pair is a pair of neighbours on the surface, in
the creases between arm and torso and between head and torso. The wall hit
closes a crease and the faces across it cross. The solver's contact filter
leaves out every pair within two rings of the mesh, so it never tests them.

Change: `filter_rings` = 1 (a vertex is tested against every face that does
not hold it). All 8 runs of grid `rings1` (Jelly and Gummy, K = 30 and 60,
r_q 5 and 20 mm) then pass every T3 gate with `I_self` = 0 after each substep.

### 4.4 A throw paid for its rigid motion (the co-moving frame)

DAT lets a vertex move `gamma * r_q / 2` in one projection, and each
projection that reaches that bound detects the contacts again. A body that
crosses the room at 8.5 m/s moves 142 mm a frame, so it paid about 20
detections a frame for rigid motion alone, at any time step: flight frames
cost twice the frames at rest.

Change: `SimSettings.comoving` (default on, `physics/sim.py`,
`physics/frame.py`). The solver gets the body in a frame that moves with the
body, and the room moves the other way. No change to the vendored solver.

What is exact in that frame and what is not:

- **Exact:** inertia, elasticity, self contact, gravity, damping and friction
  (a Galilean change of frame; with damping the frame slows down by the same
  factor as the body). The review of step 2 checked the algebra against the
  vendored code.
- **Not exact in general: the collider query.** The solver looks for the
  closest collider point from the vertex position at the START of a substep
  against the collider at the END of it. In the moving frame that is a
  world-frame query from the start position plus the motion of the frame
  over the substep (at most 28 mm at 8.5 m/s). It finds the same plane on a
  large flat face: each of the six boxes of the M0 room is 0.5 m thick and
  reaches 0.5 m past every corner, and the floor slab is 3 m wide. It can
  find another closest point, another normal, or cull the vertex, at box
  edges and corners and on curved colliders.
- **The cull.** The query leaves out a vertex farther than 5 cm from a
  collider. A frame that moves away from a surface that a vertex still
  touches would cull that vertex when it moves more than the cull radius
  minus the contact radius in one substep: above 14.4 m/s at dt 1/300 s
  (6 m/s at dt 1/120 s, so the dt 1/120 s rows of section 5 ran with a
  contact model that could differ from the world frame; they fail on
  convergence anyway). **Guard, in code since the review:** the speed of the
  frame is capped at that value (`MovingFrame.speed_cap`,
  `test_the_cap_keeps_a_touching_vertex_inside_the_cull_radius`). A body that
  is faster moves in the frame at the rest of its speed.
- M1 replaces the room and the props with analytic energies, so the limits
  of the query apply to the vendored collider path only.

Evidence: in free flight the world motion with the frame on and off agrees
to 0.2 mm (`test_comoving_frame_does_not_change_the_motion`, 8 frames; that
test compared the path after contact only to 5 cm, which says nothing, and
the comparison is removed). In contact the test is now from one state: from
each state of a wall hit, one frame at K = 120 with the frame on and with the
frame off must agree within 0.3 mm RMS
(`test_comoving_frame_agrees_at_a_wall_hit`: it passes for `"mean"`,
`"midrange"` and `"robust"`).

Profile before and after (Gummy, dt 1/120 s, K = 38, r_q 20 mm, the game at
22 to 37% of the GPU):

| Window | World frame | Co-moving frame | Detections a substep |
|---|---|---|---|
| T3 flight at 8.5 m/s | 15.0 ms | 7.3 ms | 10.3 to 0.12 |
| T1 at rest | 6.9 ms | 6.3 ms | 0.02 |

**What the gates still show (review S2).** The frame takes out the launch
velocity before the first substep, so the solver sees a thrown body at rest
and the gate "launch speed held" passes at any K. T3 then tests the DAT bound
only at the wall hit, on the speed relative to the frame. Two confirmation
runs for each chosen setting are in section 9: T3 in the world frame
(`comoving=False`: launch speed held, `I_self` 0, depth under 5 mm and no NaN
must pass; that run confirms the formula at 8.5 m/s), and T3 with a spin at
which the farthest vertex moves at 8.5 m/s about the centre (reported).

### 4.5 Body-contact stiffness

At the released stiffness of 1e3 the depth of a lying drop is 3.1 to 3.2 mm
and that of T3 is over the limit. At 1e4 the depth of T1 and T2 is 0.00 mm.
The grids start from 1e4 (section 7 has the two neighbours).

Attempt count (section 13): the gate "T3 with `I_self` = 0 on the soft
presets" took 2 of its 4 attempts (4.1 did not remove the folds, 4.3 did).
The gate "`sim_p99`" took 1 attempt (4.4). No fallback was taken.

## 5. Time step: only dt = 1/300 s passes

Grid `search` on Gummy (section 6) has every time step of the specification.
dt = 1/180 s and 1/120 s run clean (no NaN, `I_self` 0 at enough iterations),
but they fail the convergence gate at every K:

| dt | First bounce of T1 against the reference | One-frame error of T3 at the largest K |
|---|---|---|
| 1/300 s | 1 to 6% low | 0.4 to 2.3 mm |
| 1/180 s | 41 to 51% low | 3.7 to 6.2 mm (K = 25) |
| 1/120 s | 64 to 71% low | 7.2 to 7.3 mm (K = 38, r_q 10 to 20 mm) |

More iterations do not help (K = 25 against K = 15 at 1/180 s: 41.0% against
43.5%). The loss is the damping of the implicit time step, which no solver
setting removes. Section 17, "dt of 1/180 s or 1/120 s holds with DAT and
contact": it holds (it runs clean), and it is not accurate enough. The
decided consequence applies: **dt = 1/300 s**, 5 substeps a frame.

## 6. The search on Gummy (grids `search`, `refine`, `contact`)

All of section 11: dt in {1/300, 1/180, 1/120} s, r_q in {5, 10, 15, 20} mm,
K from 25 to 75 iterations a frame, then K = 10 to 13 at dt 1/300 s, then
the two contact stiffnesses and the damping rate one at a time. 153 runs, 51
settings (5 more had a formula `v_max` below 10 m/s and were not run:
`bench.grid_dropped`). Fixed: one-ring filter, co-moving frame, contact radii
2 mm (body) and 2 mm (self), rest exclusion radius 2.5 mm, `gamma` 0.85.

The frame-time columns are empty: see section 8. "valid: no, no frame time"
means that every other gate passes.

<!-- table:gummy -->
| preset | dt (s) | K | r_q (mm) | k body | k self | damping (1/s) | `v_max` (m/s) | one-frame T1 / T2 / T3 (mm) | depth T1 / T2 / T3 (mm) | `I_self` | T1 bounce / rest / wobble (%) | `sim_p99` T1 / T2 / T3 (ms) | quiet GPU | valid | reason |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gummy | 1/300 | 9 | 5 | 1e+04 | 1e+03 | 0 | 10.8 | 1.39 / 0.73 / 4.79 | 0.35 / 0.00 / 7.18 | 0 | 5.9 / 0.6 / 0.0 | - / - / - | - | no | T3:depth; T3:one_frame; no frame time |
| gummy | 1/300 | 15 | 5 | 1e+04 | 1e+03 | 0 | 14.7 | 0.25 / 0.04 / 2.31 | 0.00 / 0.00 / 1.29 | 0 | 0.8 / 0.0 / 0.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 5 | 10 | 1e+04 | 1e+03 | 0 | 16.6 | 2.53 / 0.34 / 7.53 | 6.86 / 0.00 / 19.13 | 2 | 1.9 / 0.1 / 4.0 | - / - / - | - | no | T1:depth; T3:depth; T3:i_self; T3:one_frame; no frame time |
| gummy | 1/300 | 9 | 10 | 1e+04 | 1e+03 | 0 | 21.7 | 1.68 / 0.68 / 2.32 | 0.00 / 0.00 / 5.10 | 0 | 3.9 / 0.6 / 0.0 | - / - / - | - | no | T3:depth; no frame time |
| gummy | 1/300 | 10 | 10 | 1e+04 | 1e+03 | 0 | 22.9 | 1.09 / 0.57 / 1.65 | 0.00 / 0.00 / 0.47 | 0 | 4.1 / 0.5 / 0.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 11 | 10 | 1e+04 | 1e+03 | 0 | 24.2 | 0.68 / 0.49 / 1.29 | 0.00 / 0.00 / 0.28 | 0 | 2.7 / 0.5 / 0.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 12 | 10 | 1e+04 | 1e+03 | 0 | 25.5 | 0.70 / 0.17 / 0.98 | 0.00 / 0.00 / 0.03 | 0 | 2.2 / 0.2 / 0.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 13 | 10 | 1e+04 | 1e+03 | 0 | 26.8 | 0.55 / 0.10 / 0.71 | 0.00 / 0.00 / 0.31 | 0 | 1.2 / 0.1 / 0.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 15 | 10 | 1e+04 | 1e+03 | 0 | 29.3 | 0.29 / 0.05 / 0.43 | 0.00 / 0.00 / 0.07 | 0 | 0.7 / 0.0 / 0.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 5 | 15 | 1e+04 | 1e+03 | 0 | 24.9 | 2.72 / 0.33 / 7.91 | 6.36 / 0.00 / 12.31 | 0 | 2.5 / 0.1 / 4.0 | - / - / - | - | no | T1:depth; T3:depth; T3:one_frame; no frame time |
| gummy | 1/300 | 9 | 15 | 1e+04 | 1e+03 | 0 | 32.5 | 1.13 / 0.71 / 2.23 | 0.00 / 0.00 / 5.46 | 0 | 7.5 / 0.6 / 4.0 | - / - / - | - | no | T3:depth; no frame time |
| gummy | 1/300 | 10 | 15 | 1e+04 | 1e+03 | 0 | 34.4 | 1.58 / 1.34 / 1.58 | 0.00 / 0.00 / 0.03 | 0 | 6.4 / 0.5 / 4.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 11 | 15 | 1e+04 | 1e+03 | 0 | 36.3 | 0.86 / 0.44 / 1.23 | 0.00 / 0.00 / 2.62 | 0 | 4.3 / 0.5 / 4.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 12 | 15 | 1e+04 | 1e+03 | 0 | 38.2 | 0.65 / 0.16 / 0.90 | 0.00 / 0.00 / 0.61 | 0 | 2.4 / 0.2 / 0.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 13 | 15 | 1e+04 | 1e+03 | 0 | 40.2 | 0.74 / 0.13 / 0.61 | 0.00 / 0.00 / 0.00 | 0 | 2.3 / 0.1 / 4.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 15 | 15 | 1e+04 | 1e+03 | 0 | 44.0 | 0.34 / 0.04 / 0.52 | 0.00 / 0.00 / 0.01 | 0 | 2.0 / 0.0 / 4.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 5 | 20 | 1e+04 | 1e+03 | 0 | 33.1 | 3.19 / 0.33 / 8.38 | 0.30 / 0.00 / 11.56 | 0 | 2.6 / 0.2 / 4.0 | - / - / - | - | no | T1:one_frame; T3:depth; T3:one_frame; no frame time |
| gummy | 1/300 | 9 | 20 | 3e+03 | 1e+03 | 0 | 43.3 | 2.17 / 0.69 / 2.29 | 4.97 / 0.93 / 5.65 | 0 | 13.2 / 0.5 / 15.4 | - / - / - | - | no | T3:depth; no frame time |
| gummy | 1/300 | 9 | 20 | 1e+04 | 1e+03 | 0 | 43.3 | 1.58 / 0.74 / 2.24 | 4.18 / 0.00 / 4.78 | 0 | 6.3 / 0.6 / 8.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 9 | 20 | 1e+04 | 1e+03 | 1 | 43.3 | 1.90 / 0.68 / 1.63 | 5.45 / 0.00 / 1.04 | 0 | 9.9 / 0.5 / 5.0 | - / - / - | - | no | T1:depth; no frame time |
| gummy | 1/300 | 9 | 20 | 1e+04 | 1e+04 | 0 | 43.3 | 1.31 / 0.70 / 2.27 | 4.72 / 0.00 / 4.81 | 0 | 5.2 / 0.6 / 8.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 9 | 20 | 3e+04 | 1e+03 | 0 | 43.3 | 1.10 / 0.63 / 2.27 | 4.49 / 0.00 / 0.40 | 0 | 2.7 / 0.7 / 8.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 10 | 20 | 1e+04 | 1e+03 | 0 | 45.9 | 0.93 / 0.68 / 1.61 | 1.88 / 0.00 / 0.77 | 0 | 5.6 / 0.5 / 12.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 11 | 20 | 1e+04 | 1e+03 | 0 | 48.4 | 0.85 / 0.44 / 1.18 | 0.00 / 0.00 / 0.00 | 0 | 3.4 / 0.5 / 8.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 12 | 20 | 3e+03 | 1e+03 | 0 | 51.0 | 0.88 / 0.13 / 1.00 | 1.25 / 1.74 / 1.71 | 0 | 5.3 / 0.1 / 11.5 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 12 | 20 | 1e+04 | 1e+03 | 0 | 51.0 | 0.74 / 0.18 / 0.91 | 0.00 / 0.00 / 0.04 | 0 | 1.2 / 0.2 / 8.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 12 | 20 | 1e+04 | 1e+03 | 1 | 51.0 | 0.95 / 0.16 / 0.68 | 0.00 / 0.00 / 0.00 | 0 | 3.4 / 0.2 / 5.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 12 | 20 | 1e+04 | 1e+04 | 0 | 51.0 | 0.92 / 0.17 / 0.93 | 0.00 / 0.00 / 0.37 | 0 | 2.7 / 0.2 / 8.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 12 | 20 | 3e+04 | 1e+03 | 0 | 51.0 | 0.71 / 0.18 / 1.03 | 0.00 / 0.00 / 0.00 | 0 | 1.6 / 0.2 / 8.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 13 | 20 | 1e+04 | 1e+03 | 0 | 53.5 | 0.92 / 0.12 / 0.68 | 0.00 / 0.00 / 0.01 | 0 | 1.4 / 0.1 / 4.0 | - / - / - | - | no | no frame time |
| gummy | 1/300 | 15 | 20 | 1e+04 | 1e+03 | 0 | 58.6 | 0.30 / 0.05 / 0.39 | 0.00 / 0.00 / 0.00 | 0 | 1.6 / 0.0 / 4.0 | - / - / - | - | no | no frame time |
| gummy | 1/180 | 25 | 5 | 1e+04 | 1e+03 | 0 | 12.6 | 2.86 / 0.37 / 6.15 | 0.00 / 0.00 / 0.37 | 0 | 41.2 / 0.0 / 24.0 | - / - / - | - | no | T1:statistics; T3:one_frame; no frame time |
| gummy | 1/180 | 8 | 10 | 1e+04 | 1e+03 | 0 | 12.2 | 5.98 / 0.77 / 13.20 | 2.44 / 0.00 / 17.76 | 0 | 51.1 / 0.4 / 4.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:depth; T3:one_frame; no frame time |
| gummy | 1/180 | 15 | 10 | 1e+04 | 1e+03 | 0 | 17.6 | 2.89 / 0.34 / 5.23 | 0.00 / 0.00 / 0.08 | 0 | 43.6 / 0.0 / 24.0 | - / - / - | - | no | T1:statistics; T3:one_frame; no frame time |
| gummy | 1/180 | 25 | 10 | 1e+04 | 1e+03 | 0 | 25.2 | 2.80 / 0.39 / 3.73 | 0.00 / 0.00 / 1.81 | 0 | 41.0 / 0.0 / 24.0 | - / - / - | - | no | T1:statistics; T3:one_frame; no frame time |
| gummy | 1/180 | 8 | 15 | 1e+04 | 1e+03 | 0 | 18.4 | 5.80 / 0.78 / 13.09 | 2.34 / 0.00 / 17.55 | 0 | 50.3 / 0.4 / 28.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:depth; T3:one_frame; no frame time |
| gummy | 1/180 | 15 | 15 | 1e+04 | 1e+03 | 0 | 26.4 | 2.94 / 0.36 / 5.04 | 0.00 / 0.00 / 0.44 | 0 | 43.5 / 0.1 / 24.0 | - / - / - | - | no | T1:statistics; T3:one_frame; no frame time |
| gummy | 1/180 | 25 | 15 | 1e+04 | 1e+03 | 0 | 37.9 | 2.80 / 0.38 / 3.87 | 0.00 / 0.00 / 0.00 | 0 | 41.1 / 0.0 / 24.0 | - / - / - | - | no | T1:statistics; T3:one_frame; no frame time |
| gummy | 1/180 | 8 | 20 | 1e+04 | 1e+03 | 0 | 24.5 | 6.20 / 0.76 / 13.11 | 1.76 / 0.00 / 17.28 | 0 | 49.3 / 0.4 / 28.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:depth; T3:one_frame; no frame time |
| gummy | 1/180 | 15 | 20 | 1e+04 | 1e+03 | 0 | 35.2 | 2.94 / 0.35 / 5.00 | 0.00 / 0.00 / 0.03 | 0 | 43.3 / 0.1 / 28.0 | - / - / - | - | no | T1:statistics; T3:one_frame; no frame time |
| gummy | 1/180 | 25 | 20 | 1e+04 | 1e+03 | 0 | 50.5 | 2.81 / 0.39 / 4.00 | 0.00 / 0.00 / 2.28 | 0 | 41.0 / 0.0 / 24.0 | - / - / - | - | no | T1:statistics; T3:one_frame; no frame time |
| gummy | 1/120 | 38 | 5 | 1e+04 | 1e+03 | 0 | 11.7 | 5.41 / 0.72 / 26.14 | 0.00 / 0.00 / 249.97 | 886 | 63.8 / 0.1 / 8.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:depth; T3:i_self; T3:one_frame; T3:step_scale; no frame time |
| gummy | 1/120 | 12 | 10 | 1e+04 | 1e+03 | 0 | 10.2 | 9.50 / 1.25 / 25.01 | 1.86 / 0.00 / 128.38 | 6 | 71.1 / 1.3 / 32.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:depth; T3:i_self; T3:one_frame; T3:step_scale; no frame time |
| gummy | 1/120 | 22 | 10 | 1e+04 | 1e+03 | 0 | 15.3 | 5.75 / 0.78 / 9.91 | 0.00 / 0.00 / 0.72 | 0 | 66.9 / 0.4 / 28.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:one_frame; no frame time |
| gummy | 1/120 | 38 | 10 | 1e+04 | 1e+03 | 0 | 23.5 | 5.41 / 0.71 / 7.15 | 0.00 / 0.00 / 0.00 | 0 | 63.7 / 0.1 / 8.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:one_frame; no frame time |
| gummy | 1/120 | 12 | 15 | 1e+04 | 1e+03 | 0 | 15.3 | 8.90 / 1.21 / 16.89 | 0.00 / 0.00 / 8.28 | 0 | 70.7 / 1.3 / 28.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:depth; T3:one_frame; no frame time |
| gummy | 1/120 | 22 | 15 | 1e+04 | 1e+03 | 0 | 22.9 | 5.68 / 0.76 / 7.94 | 0.00 / 0.00 / 0.17 | 0 | 66.3 / 0.4 / 28.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:one_frame; no frame time |
| gummy | 1/120 | 38 | 15 | 1e+04 | 1e+03 | 0 | 35.2 | 5.39 / 0.71 / 7.19 | 0.00 / 0.00 / 0.00 | 0 | 63.6 / 0.1 / 8.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:one_frame; no frame time |
| gummy | 1/120 | 12 | 20 | 1e+04 | 1e+03 | 0 | 20.4 | 8.72 / 1.23 / 15.76 | 0.43 / 0.24 / 4.67 | 0 | 69.7 / 1.3 / 28.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:one_frame; no frame time |
| gummy | 1/120 | 22 | 20 | 1e+04 | 1e+03 | 0 | 30.6 | 5.60 / 0.78 / 7.78 | 0.00 / 0.00 / 0.00 | 0 | 66.4 / 0.4 / 28.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:one_frame; no frame time |
| gummy | 1/120 | 38 | 20 | 1e+04 | 1e+03 | 0 | 46.9 | 5.42 / 0.72 / 7.32 | 0.00 / 0.00 / 0.00 | 0 | 63.7 / 0.1 / 8.0 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:one_frame; no frame time |
<!-- /table:gummy -->

Reading:

- dt 1/300 s: K = 5 fails (depth to 19 mm, one-frame error to 8.4 mm). K = 9
  passes at r_q 20 mm only (T3 depth 4.78 mm, close to the limit; at 5, 10 and
  15 mm the T3 depth is 5.1 to 7.2 mm). **K = 10 and more pass at r_q 10, 15
  and 20 mm.** K = 15 also passes at r_q 5 mm.
- The gate that binds on Gummy is the T3 depth and the T3 one-frame error at
  the wall hit. T1 and T2 are far inside their limits from K = 10 on.
- Body-contact stiffness (r_q 20 mm): 3e3 fails at K = 9 (T3 depth 5.65 mm)
  and passes at K = 12 with depths of 1.3 to 1.7 mm. 1e4 and 3e4 hold the
  depth at 0.0 to 0.4 mm at K = 12. 3e4 does not cost convergence (T3
  one-frame error 1.03 mm against 0.91 mm). **1e4 stays.**
- Self-contact stiffness 1e4 against 1e3: no gain (same one-frame error,
  same depth). **1e3 (the released value) stays.**
- Damping 1 /s against 0: the T3 one-frame error falls by a quarter (K = 12:
  0.68 against 0.91 mm; K = 9: 1.63 against 2.24 mm), and at K = 9 the T1
  depth fails (5.45 mm). Gummy does not need it. It is tried on the stiff
  presets (section 7).

## 7. The other presets (grid `presets`)

The settings that pass on Gummy, on Jelly, Rubber and Dough (dt 1/300 s,
K = 10, 12, 15 at r_q 10, 15, 20 mm and K = 9 at r_q 20 mm). The orchestrator
stopped this sweep at 65 of 90 runs when the GPU hold began (section 12): all
of Jelly and Rubber are in, Dough has 4 runs.

<!-- table:presets -->
| preset | dt (s) | K | r_q (mm) | k body | k self | damping (1/s) | `v_max` (m/s) | one-frame T1 / T2 / T3 (mm) | depth T1 / T2 / T3 (mm) | `I_self` | T1 bounce / rest / wobble (%) | `sim_p99` T1 / T2 / T3 (ms) | quiet GPU | valid | reason |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| jelly | 1/300 | 10 | 10 | 1e+04 | 1e+03 | 0 | 22.9 | 0.55 / 0.15 / 2.33 | 0.00 / 0.00 / 0.00 | 0 | 1.3 / 0.1 / 3.1 | - / - / - | - | no | no frame time |
| jelly | 1/300 | 12 | 10 | 1e+04 | 1e+03 | 0 | 25.5 | 0.36 / 0.03 / 1.72 | 0.00 / 0.00 / 0.00 | 0 | 1.4 / 0.0 / 0.0 | - / - / - | - | no | no frame time |
| jelly | 1/300 | 15 | 10 | 1e+04 | 1e+03 | 0 | 29.3 | 0.13 / 0.02 / 0.83 | 0.00 / 0.00 / 0.00 | 0 | 0.3 / 0.0 / 0.0 | - / - / - | - | no | no frame time |
| jelly | 1/300 | 10 | 15 | 1e+04 | 1e+03 | 0 | 34.4 | 0.63 / 0.14 / 2.16 | 0.00 / 0.00 / 0.50 | 0 | 2.3 / 0.1 / 3.1 | - / - / - | - | no | no frame time |
| jelly | 1/300 | 12 | 15 | 1e+04 | 1e+03 | 0 | 38.2 | 0.38 / 0.03 / 1.12 | 0.00 / 0.00 / 2.87 | 0 | 1.1 / 0.0 / 0.0 | - / - / - | - | no | no frame time |
| jelly | 1/300 | 15 | 15 | 1e+04 | 1e+03 | 0 | 44.0 | 0.19 / 0.02 / 0.78 | 0.00 / 0.00 / 0.00 | 0 | 0.0 / 0.0 / 0.0 | - / - / - | - | no | no frame time |
| jelly | 1/300 | 9 | 20 | 1e+04 | 1e+03 | 0 | 43.3 | 0.92 / 0.20 / 1.96 | 5.10 / 0.00 / 1.89 | 0 | 1.4 / 0.1 / 3.1 | - / - / - | - | no | T1:depth; no frame time |
| jelly | 1/300 | 10 | 20 | 1e+04 | 1e+03 | 0 | 45.9 | 0.67 / 0.14 / 1.72 | 0.00 / 0.00 / 2.34 | 0 | 2.6 / 0.1 / 3.1 | - / - / - | - | no | no frame time |
| jelly | 1/300 | 12 | 20 | 1e+04 | 1e+03 | 0 | 51.0 | 0.47 / 0.03 / 1.13 | 0.00 / 0.00 / 2.42 | 0 | 1.0 / 0.0 / 0.0 | - / - / - | - | no | no frame time |
| jelly | 1/300 | 15 | 20 | 1e+04 | 1e+03 | 0 | 58.6 | 0.19 / 0.02 / 0.86 | 0.00 / 0.00 / 0.00 | 0 | 0.1 / 0.0 / 0.0 | - / - / - | - | no | no frame time |
| rubber | 1/300 | 10 | 10 | 1e+04 | 1e+03 | 0 | 22.9 | 1.46 / 0.47 / 7.08 | 0.05 / 0.00 / 7.10 | 0 | 5.8 / 0.0 / 7.7 | - / - / - | - | no | T3:depth; T3:one_frame; no frame time |
| rubber | 1/300 | 12 | 10 | 1e+04 | 1e+03 | 0 | 25.5 | 1.16 / 0.37 / 5.32 | 0.08 / 0.00 / 0.68 | 0 | 5.7 / 0.1 / 3.8 | - / - / - | - | no | T3:one_frame; no frame time |
| rubber | 1/300 | 15 | 10 | 1e+04 | 1e+03 | 0 | 29.3 | 0.65 / 0.24 / 3.37 | 0.09 / 0.00 / 0.55 | 0 | 5.6 / 0.0 / 3.8 | - / - / - | - | no | T3:one_frame; no frame time |
| rubber | 1/300 | 10 | 15 | 1e+04 | 1e+03 | 0 | 34.4 | 1.69 / 0.49 / 7.20 | 0.28 / 0.00 / 6.73 | 0 | 10.5 / 0.0 / 3.8 | - / - / - | - | no | T3:depth; T3:one_frame; no frame time |
| rubber | 1/300 | 12 | 15 | 1e+04 | 1e+03 | 0 | 38.2 | 1.05 / 0.41 / 5.24 | 0.05 / 0.00 / 0.62 | 0 | 6.1 / 0.0 / 3.8 | - / - / - | - | no | T3:one_frame; no frame time |
| rubber | 1/300 | 15 | 15 | 1e+04 | 1e+03 | 0 | 44.0 | 0.66 / 0.23 / 3.50 | 0.18 / 0.00 / 2.45 | 0 | 4.8 / 0.1 / 3.8 | - / - / - | - | no | T3:one_frame; no frame time |
| rubber | 1/300 | 9 | 20 | 1e+04 | 1e+03 | 0 | 43.3 | 2.50 / 0.60 / 8.46 | 1.60 / 0.00 / 6.88 | 0 | 6.2 / 0.1 / 19.2 | - / - / - | - | no | T3:depth; T3:one_frame; no frame time |
| rubber | 1/300 | 10 | 20 | 1e+04 | 1e+03 | 0 | 45.9 | 1.75 / 0.51 / 7.26 | 1.17 / 0.00 / 3.44 | 0 | 9.4 / 0.0 / 15.4 | - / - / - | - | no | T3:one_frame; no frame time |
| rubber | 1/300 | 12 | 20 | 1e+04 | 1e+03 | 0 | 51.0 | 1.10 / 0.41 / 5.41 | 0.07 / 0.00 / 0.80 | 0 | 10.9 / 0.0 / 15.4 | - / - / - | - | no | T3:one_frame; no frame time |
| rubber | 1/300 | 15 | 20 | 1e+04 | 1e+03 | 0 | 58.6 | 0.82 / 0.23 / 3.46 | 0.14 / 0.00 / 0.58 | 0 | 6.0 / 0.0 / 11.5 | - / - / - | - | no | T3:one_frame; no frame time |
| dough | 1/300 | 10 | 10 | 1e+04 | 1e+03 | 0 | 22.9 | 5.56 / 1.24 / 13.11 | 0.73 / 0.27 / 6.78 | 0 | 13.9 / 0.4 / 58.3 | - / - / - | - | no | T1:one_frame; T1:statistics; T3:depth; T3:one_frame; no frame time |
| dough | 1/300 | 10 | 15 | 1e+04 | 1e+03 | 0 | 34.4 | 5.51 / - / - | 0.73 / - / - | 0 | 7.3 / 0.5 / 8.3 | - / - / - | - | no | T1:one_frame; incomplete; no frame time; too few states |
<!-- /table:presets -->

Reading:

- **Jelly**: K = 10 and more pass at r_q 10, 15 and 20 mm. K = 9 at r_q 20 mm
  fails (T1 depth 5.10 mm). Jelly has 1 to 7 inverted tets for a few
  substeps at the wall hit of T3 (recorded, not a gate of section 11).
- **Rubber**: T1 and T2 pass from K = 10. T3 fails the one-frame error at
  every K up to 15: 7.1 to 8.5 mm (K = 9, 10), 5.2 to 5.4 mm (K = 12), 3.4 to
  3.5 mm (K = 15), against a limit of 3 mm. The worst state is always frame
  14, the wall hit. The error falls by half for each 5 iterations, so K = 17
  or 18 should pass. `K_ref` = 60.
- **Dough**: K = 10 fails T1 (one-frame error 5.5 mm) and T3 (13.1 mm, depth
  6.8 mm). By the trend of Rubber, K = 20 to 22 is needed. `K_ref` of T3 at
  r_q 10 mm is 120 (verified at 240): the one case where the first doubling
  was needed.
- The stiffer the preset, the more iterations the wall hit needs. This is
  the released checkpoint's behaviour (section 17: "converges on a chunky
  limbed solid in few iterations"): true for 25 and 80 kPa at 50 iterations
  a frame, not for 200 and 400 kPa.

Next, on the final path (grid `final`, section 8.2): Rubber at K = 15 to 20
and Dough at K = 18 to 25, r_q 20 mm, with a damping of 0 and of 1 /s.

## 8. Frame time (final path, quiet GPU)

Every frame time here is from tool `m0-4` or `m0-5` with `--require-clean`: three
readings in a row with at most 35% GPU load and 4.3 GiB of GPU memory from
other programs and at most 50% host CPU load, checked before and after the
run. The measured load was 1 to 7% and 2.7 GiB.

The cost model from the search still holds: about 0.075 ms an iteration and
about 0.3 ms of fixed cost a substep, and **the impact frames are the cost**.
With buffers reserved there is no graph capture, no grid rebuild, no overflow
and no host detection in any timed frame.

### 8.1 Grid `frame`: the radius, and attempt 2 on `sim_p99`

Gummy, K = 10, dt 1/300 s. `sim_p99` of T1 / T3 in ms, 716 and 714 timed
frames, one run each:

| r_q | `"mean"` | `"midrange"` | `"robust"` |
|---|---|---|---|
| 10 mm | 6.17 / 12.68 | 7.29 / 11.38 | 6.72 / 12.90 |
| 15 mm | 6.07 / 10.63 | 6.02 / 10.34 | 6.95 / 10.34 |
| 20 mm | 5.93 / **9.17** | 5.94 / 9.29 | 6.93 / 10.20 |

Stage profile at r_q 20 mm (`runs/m0/profile_mean.json`,
`profile_midrange.json`), contact detections a substep:

| Window | `"mean"` | `"midrange"` |
|---|---|---|
| Dense contact (T2, 0.75 to 1.5 s) | 0.04 | 0.04 |
| Fast flight and wall hits (T3, 0 to 0.75 s) | 1.30 | 1.21 |
| First wall hit (T3, 0.2 to 0.35 s, 9 frames) | 3.24 | 3.09 |

**Attempt 2 of 4 (hypothesis: the `"midrange"` frame lowers the number of DAT
refreshes at an impact): false at r_q 20 mm.** The frame rule changes the
detections at the wall by 5%, and `sim_p99` by less than the spread between
runs. At r_q 10 mm it gives 1.3 ms, which is not enough there. The refreshes
at the wall come from the deformation: the front of the body has stopped and
the back still moves at 8.5 m/s, and no rigid frame makes both slow.

What each change gives on the T3 wall hit (Gummy, K = 10):

| Change | T3 `sim_p99` | Counts as |
|---|---|---|
| r_q 10 mm, `"mean"` (final path) | 12.68 ms | start |
| r_q 15 mm | 10.63 ms | search axis |
| r_q 20 mm | 9.17 ms | search axis |
| `"midrange"` at r_q 20 mm | 9.29 ms | attempt 2: no gain |
| `"robust"` at r_q 20 mm | 10.20 ms | attempt 2: no gain |
| Damping 1 /s (Rubber, K = 15 to 20) | 0.5 to 1.3 ms lower | search axis |

Decision: **r_q = 20 mm and `"mean"`** (`CHOSEN_RADIUS`, `CHOSEN_FRAME` in
`physics/grids.py`). `K_ref` is verified with `"mean"`.

### 8.2 Grids `final` and `times`: every setting around `K_base`

One gates run and one timed run for each setting and test. r_q 20 mm,
`"mean"`, tool `m0-4`, references `r3`.

<!-- table:final -->
| preset | dt (s) | K | r_q (mm) | k body | k self | damping (1/s) | `v_max` (m/s) | one-frame T1 / T2 / T3 (mm) | depth T1 / T2 / T3 (mm) | `I_self` | T1 bounce / rest / wobble (%) | `sim_p99` T1 / T2 / T3 (ms) | quiet GPU | valid | reason |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| jelly | 1/300 | 9 | 20 | 1e+04 | 1e+03 | 0 | 43.3 | 0.95 / 0.19 / 1.97 | 6.26 / 0.00 / 0.73 | 0 | 1.5 / 0.0 / 3.1 | 6.12 / 6.35 / 9.06 | yes | no | T1:depth |
| jelly | 1/300 | 9 | 20 | 1e+04 | 1e+03 | 1 | 43.3 | 0.65 / 0.18 / 1.11 | 0.00 / 0.00 / 2.54 | 0 | 1.2 / 0.1 / 0.0 | 5.55 / 6.08 / 8.18 | yes | **yes** |  |
| jelly | 1/300 | 10 | 20 | 1e+04 | 1e+03 | 0 | 45.9 | 0.63 / 0.50 / 1.74 | 0.51 / 0.00 / 0.00 | 0 | 2.0 / 0.1 / 3.1 | 6.35 / 7.09 / 10.07 | yes | no | T3:sim_p99 |
| jelly | 1/300 | 10 | 20 | 1e+04 | 1e+03 | 1 | 45.9 | 0.56 / 0.12 / 0.95 | 0.23 / 0.00 / 1.45 | 0 | 1.0 / 0.0 / 0.0 | 5.88 / 6.42 / 8.57 | yes | **yes** |  |
| jelly | 1/300 | 11 | 20 | 1e+04 | 1e+03 | 0 | 48.4 | 0.56 / 0.06 / 1.31 | 0.00 / 0.00 / 0.00 | 0 | 0.9 / 0.1 / 0.0 | 6.38 / 7.73 / 10.24 | yes | no | T3:sim_p99 |
| jelly | 1/300 | 11 | 20 | 1e+04 | 1e+03 | 1 | 48.4 | 0.52 / 0.05 / 0.88 | 0.00 / 0.00 / 1.45 | 0 | 1.4 / 0.1 / 0.0 | 6.03 / 7.18 / 8.97 | yes | **yes** |  |
| jelly | 1/300 | 12 | 20 | 1e+04 | 1e+03 | 0 | 51.0 | 0.49 / 0.03 / 1.18 | 0.00 / 0.00 / 0.00 | 0 | 0.8 / 0.0 / 0.0 | 6.87 / 7.78 / 10.09 | yes | no | T3:sim_p99 |
| jelly | 1/300 | 12 | 20 | 1e+04 | 1e+03 | 1 | 51.0 | 0.36 / 0.03 / 0.69 | 0.00 / 0.00 / 0.00 | 0 | 1.0 / 0.0 / 0.0 | 6.48 / 7.27 / 9.04 | yes | **yes** |  |
| gummy | 1/300 | 9 | 20 | 1e+04 | 1e+03 | 0 | 43.3 | 1.13 / 0.67 / 2.24 | 4.75 / 0.00 / 2.44 | 0 | 6.1 / 0.6 / 8.0 | 5.28 / 6.89 / 8.91 | yes | **yes** |  |
| gummy | 1/300 | 9 | 20 | 1e+04 | 1e+03 | 1 | 43.3 | 1.87 / 0.62 / 1.59 | 2.60 / 0.00 / 1.62 | 0 | 10.6 / 0.5 / 5.0 | 18.10 / 6.20 / 14.18 | yes | no | T1:sim_p99; T3:sim_p99 |
| gummy | 1/300 | 10 | 20 | 1e+04 | 1e+03 | 0 | 45.9 | 0.97 / 0.68 / 1.62 | 2.10 / 0.00 / 0.79 | 0 | 3.3 / 0.5 / 8.0 | 6.06 / 7.05 / 9.60 | yes | **yes** |  |
| gummy | 1/300 | 10 | 20 | 1e+04 | 1e+03 | 1 | 45.9 | 1.39 / 0.67 / 1.20 | 1.07 / 0.00 / 1.22 | 0 | 6.8 / 0.5 / 5.0 | 5.77 / 6.52 / 8.40 | yes | **yes** |  |
| gummy | 1/300 | 11 | 20 | 1e+04 | 1e+03 | 0 | 48.4 | 0.93 / 0.50 / 1.22 | 0.27 / 0.00 / 0.12 | 0 | 4.2 / 0.5 / 8.0 | 6.06 / 6.85 / 10.23 | yes | no | T3:sim_p99 |
| gummy | 1/300 | 11 | 20 | 1e+04 | 1e+03 | 1 | 48.4 | 1.49 / 0.50 / 0.90 | 0.00 / 0.00 / 0.04 | 0 | 5.7 / 0.5 / 5.0 | 6.23 / 7.24 / 8.76 | yes | **yes** |  |
| gummy | 1/300 | 12 | 20 | 1e+04 | 1e+03 | 0 | 51.0 | 0.94 / 0.16 / 0.93 | 0.00 / 0.00 / 0.97 | 0 | 0.8 / 0.2 / 8.0 | 6.96 / 7.38 / 10.09 | yes | no | T3:sim_p99 |
| gummy | 1/300 | 12 | 20 | 1e+04 | 1e+03 | 1 | 51.0 | 1.09 / 0.18 / 0.68 | 0.00 / 0.00 / 0.00 | 0 | 4.9 / 0.1 / 5.0 | 6.48 / 7.09 / 8.86 | yes | **yes** |  |
| rubber | 1/300 | 15 | 20 | 1e+04 | 1e+03 | 0 | 58.6 | 0.80 / 0.23 / 3.42 | 0.13 / 0.00 / 0.53 | 0 | 6.3 / 0.0 / 15.4 | 7.74 / 9.25 / 10.98 | yes | no | T3:one_frame; T3:sim_p99 |
| rubber | 1/300 | 15 | 20 | 1e+04 | 1e+03 | 1 | 58.6 | 0.59 / 0.22 / 2.64 | 0.02 / 0.00 / 0.38 | 0 | 7.2 / 0.1 / 0.0 | 7.90 / 8.15 / 9.80 | yes | **yes** |  |
| rubber | 1/300 | 16 | 20 | 1e+04 | 1e+03 | 0 | 61.2 | 0.76 / 0.21 / 3.02 | 0.15 / 0.00 / 0.59 | 0 | 5.1 / 0.1 / 15.4 | 8.32 / 8.93 / 10.91 | yes | no | T3:one_frame; T3:sim_p99 |
| rubber | 1/300 | 16 | 20 | 1e+04 | 1e+03 | 1 | 61.2 | 0.55 / 0.19 / 2.31 | 0.03 / 0.00 / 0.82 | 0 | 5.1 / 0.0 / 0.0 | 9.08 / 9.15 / 10.42 | yes | no | T3:sim_p99 |
| rubber | 1/300 | 17 | 20 | 1e+04 | 1e+03 | 0 | 63.7 | 0.66 / 0.20 / 2.47 | 0.08 / 0.00 / 0.55 | 0 | 6.0 / 0.1 / 15.4 | 8.60 / 9.64 / 11.70 | yes | no | T3:sim_p99 |
| rubber | 1/300 | 17 | 20 | 1e+04 | 1e+03 | 1 | 63.7 | 0.47 / 0.17 / 2.07 | 0.01 / 0.00 / 0.32 | 0 | 5.9 / 0.0 / 0.0 | 8.55 / 9.49 / 10.96 | yes | no | T3:sim_p99 |
| rubber | 1/300 | 18 | 20 | 1e+04 | 1e+03 | 0 | 66.3 | 0.63 / 0.19 / 2.25 | 0.07 / 0.00 / 0.55 | 0 | 4.7 / 0.0 / 15.4 | 8.91 / 9.66 / 12.26 | yes | no | T3:sim_p99 |
| rubber | 1/300 | 18 | 20 | 1e+04 | 1e+03 | 1 | 66.3 | 0.43 / 0.18 / 1.76 | 0.03 / 0.00 / 0.37 | 0 | 4.2 / 0.0 / 0.0 | 8.53 / 10.96 / 10.90 | yes | no | T2:sim_p99; T3:sim_p99 |
| rubber | 1/300 | 20 | 20 | 1e+04 | 1e+03 | 0 | 71.4 | 0.56 / 0.14 / 1.62 | 0.04 / 0.00 / 0.55 | 0 | 3.6 / 0.0 / 11.5 | 10.30 / 10.62 / 12.62 | yes | no | T1:sim_p99; T2:sim_p99; T3:sim_p99 |
| rubber | 1/300 | 20 | 20 | 1e+04 | 1e+03 | 1 | 71.4 | 0.33 / 0.14 / 3.23 | 0.00 / 0.00 / 0.34 | 0 | 3.1 / 0.0 / 0.0 | 9.42 / 13.00 / 11.54 | yes | no | T2:sim_p99; T3:one_frame; T3:sim_p99 |
| dough | 1/300 | 18 | 20 | 1e+04 | 1e+03 | 0 | 66.3 | 1.60 / 0.48 / 6.47 | 0.61 / 0.26 / 1.43 | 0 | 3.7 / 0.2 / 8.7 | 8.73 / 10.12 / 11.42 | yes | no | T2:sim_p99; T3:one_frame; T3:sim_p99 |
| dough | 1/300 | 18 | 20 | 1e+04 | 1e+03 | 1 | 66.3 | 1.41 / 0.48 / 4.99 | 0.52 / 1.50 / 1.02 | 0 | 3.0 / 0.2 / 5.6 | 8.77 / 10.79 / 10.65 | yes | no | T2:sim_p99; T3:one_frame; T3:sim_p99 |
| dough | 1/300 | 20 | 20 | 1e+04 | 1e+03 | 0 | 71.4 | 1.35 / 0.43 / 5.17 | 0.58 / 1.58 / 1.23 | 0 | 2.4 / 0.1 / 8.7 | 9.41 / 10.27 / 12.50 | yes | no | T2:sim_p99; T3:one_frame; T3:sim_p99 |
| dough | 1/300 | 20 | 20 | 1e+04 | 1e+03 | 1 | 71.4 | 1.16 / 0.40 / 4.36 | 0.49 / 1.58 / 0.98 | 0 | 2.8 / 0.2 / 5.6 | 9.17 / 10.20 / 11.64 | yes | no | T2:sim_p99; T3:one_frame; T3:sim_p99 |
| dough | 1/300 | 22 | 20 | 1e+04 | 1e+03 | 0 | 76.5 | 1.11 / 0.34 / 4.61 | 0.60 / 0.25 / 1.17 | 0 | 3.1 / 0.1 / 8.7 | 9.89 / 10.96 / 13.19 | yes | no | T2:sim_p99; T3:one_frame; T3:sim_p99 |
| dough | 1/300 | 22 | 20 | 1e+04 | 1e+03 | 1 | 76.5 | 1.01 / 0.32 / 3.83 | 0.47 / 0.81 / 1.01 | 0 | 1.3 / 0.1 / 5.6 | 9.83 / 10.77 / 12.25 | yes | no | T2:sim_p99; T3:one_frame; T3:sim_p99 |
| dough | 1/300 | 25 | 20 | 1e+04 | 1e+03 | 0 | 84.1 | 0.83 / 0.29 / 3.48 | 0.54 / 1.29 / 1.17 | 0 | 3.0 / 0.1 / 8.7 | 10.96 / 25.77 / 13.57 | yes | no | T1:sim_p99; T2:sim_p99; T3:one_frame; T3:sim_p99 |
| dough | 1/300 | 25 | 20 | 1e+04 | 1e+03 | 1 | 84.1 | 0.83 / 0.26 / 3.21 | 0.45 / 1.49 / 0.95 | 0 | 1.3 / 0.1 / 5.6 | 12.11 / 11.68 / 13.80 | yes | no | T1:sim_p99; T2:sim_p99; T3:one_frame; T3:sim_p99 |
<!-- /table:final -->

- **Gummy** is valid at K = 9 and K = 10 with no damping (K = 9 has a T1
  depth of 4.75 mm against the limit of 5 mm), and at K = 10 to 12 with a
  damping of 1 /s. Gummy K = 9 with damping shows 18.10 ms on T1 and
  14.18 ms on T3: one slow run (its neighbours take 5.8 to 6.5 ms on T1).
  It was not measured again, and K = 9 with damping is not a candidate.
- **Jelly** with no damping passes every gate but the frame time from
  K = 10: its T3 takes 10.07 to 10.24 ms at K = 10 to 12 in this one run.
  With a damping of 1 /s it is valid at K = 9 to 12 (8.18 to 9.04 ms).
- **Rubber** has one valid setting: K = 15 with a damping of 1 /s (T3
  one-frame error 2.64 mm against 3 mm, `sim_p99` 9.80 ms). Without damping
  the one-frame error of T3 needs K = 17 (2.47 mm), which takes 11.7 ms.
- **Dough** has no valid setting. The one-frame error of T3 stays above 3 mm
  up to K = 25 (3.21 mm with damping), and K = 18 already takes 10.7 ms.
- A damping of 1 /s lowers the T3 frame time by 0.5 to 1.5 ms at the same K
  on every preset (less motion after the impact, fewer DAT refreshes), and
  the one-frame error of T3 by a quarter.

### 8.3 Confirmation: three runs, the worst decides (review S8)

Six candidates (`CONFIRM` in `physics/grids.py`): Jelly K = 10 with a
damping of 0 and 1 /s, Gummy K = 9, K = 10, and K = 10 with damping, Rubber
K = 15 with damping. Grid `confirm` is mode `full`: every gate and the frame
time in one run, on a quiet GPU.

**First, tool `m0-4` (folders `confirm1_m04` to `confirm3_m04`): every
candidate passes every physics gate in every run, and every candidate fails
`sim_p99` in at least one run.**

<!-- table:confirm_m04 -->
| preset | K | damping (1/s) | r_q (mm) | test | runs | one-frame max, best to worst run (mm) | depth, best to worst run (mm) | `I_self`, worst | `sim_p99`, best to worst run (ms) | failed in any run | passes in every run |
|---|---|---|---|---|---|---|---|---|---|---|---|
| jelly | 10 | 0 | 20 | T1 | 3 | 0.71 to 0.72 | 0.05 to 1.91 | 0 | 6.19 to 7.24 | - | **yes** |
| jelly | 10 | 0 | 20 | T2 | 3 | 0.13 to 0.14 | 0.00 to 0.00 | 0 | 7.99 to 10.72 | sim_p99 | no |
| jelly | 10 | 0 | 20 | T3 | 3 | 1.74 to 1.77 | 0.00 to 2.86 | 0 | 9.02 to 11.61 | sim_p99 | no |
| jelly | 10 | 1 | 20 | T1 | 3 | 0.48 to 0.78 | 0.00 to 0.03 | 0 | 5.86 to 6.24 | - | **yes** |
| jelly | 10 | 1 | 20 | T2 | 3 | 0.12 to 0.86 | 0.00 to 0.00 | 0 | 6.85 to 8.48 | - | **yes** |
| jelly | 10 | 1 | 20 | T3 | 3 | 0.93 to 1.00 | 1.24 to 2.23 | 0 | 9.44 to 10.37 | sim_p99 | no |
| gummy | 9 | 0 | 20 | T1 | 3 | 1.07 to 1.42 | 4.59 to 4.80 | 0 | 5.56 to 5.73 | - | **yes** |
| gummy | 9 | 0 | 20 | T2 | 3 | 0.65 to 0.74 | 0.00 to 0.00 | 0 | 8.92 to 9.83 | - | **yes** |
| gummy | 9 | 0 | 20 | T3 | 3 | 2.20 to 2.26 | 2.23 to 2.92 | 0 | 9.54 to 11.96 | sim_p99 | no |
| gummy | 10 | 0 | 20 | T1 | 3 | 0.92 to 1.04 | 2.10 to 2.23 | 0 | 5.83 to 6.37 | - | **yes** |
| gummy | 10 | 0 | 20 | T2 | 3 | 0.59 to 0.65 | 0.00 to 0.00 | 0 | 7.31 to 12.15 | sim_p99 | no |
| gummy | 10 | 0 | 20 | T3 | 3 | 1.58 to 1.65 | 0.62 to 3.75 | 0 | 9.54 to 15.75 | sim_p99 | no |
| gummy | 10 | 1 | 20 | T1 | 3 | 1.05 to 1.34 | 0.91 to 1.26 | 0 | 5.70 to 5.93 | - | **yes** |
| gummy | 10 | 1 | 20 | T2 | 3 | 0.65 to 0.68 | 0.00 to 0.00 | 0 | 7.92 to 10.22 | sim_p99 | no |
| gummy | 10 | 1 | 20 | T3 | 3 | 1.20 to 1.22 | 1.19 to 1.29 | 0 | 8.46 to 11.40 | sim_p99 | no |
| rubber | 15 | 1 | 20 | T1 | 3 | 0.59 to 0.65 | 0.01 to 0.05 | 0 | 7.08 to 7.57 | - | **yes** |
| rubber | 15 | 1 | 20 | T2 | 3 | 0.21 to 0.23 | 0.00 to 0.58 | 0 | 8.12 to 10.82 | sim_p99 | no |
| rubber | 15 | 1 | 20 | T3 | 3 | 2.56 to 2.70 | 0.32 to 0.35 | 0 | 9.63 to 12.56 | sim_p99 | no |

| preset | K | damping (1/s) | every test passes in every run |
|---|---|---|---|
| jelly | 10 | 0 | no |
| jelly | 10 | 1 | no |
| gummy | 9 | 0 | no |
| gummy | 10 | 0 | no |
| gummy | 10 | 1 | no |
| rubber | 15 | 1 | no |
<!-- /table:confirm_m04 -->

The per-frame times of these runs show two causes, and neither is the cost
of the solver:

1. **A start effect of the timed pass in mode `full`.** The timed pass runs
   the test six times in a row. The first 28 frames of the first repetition
   are slower than the same frames of the other five. Ratio, median over the
   54 runs: 1.47 at frame 0, 1.44 at frame 12, 1.30 at frame 16, 1.16 at
   frame 20, 1.02 at frame 28, 1.00 after. The wall hit of T3 is at frames
   12 to 19, inside that window: 11 to 18 ms in the first repetition, 8 to
   10 ms in each of the other five. In mode `timing` (grids `times`,
   `frame`, `ctimes`) the same ratio is 1.00 to 1.03. In mode `full` the
   GPU does little for a long time before the timed pass (the pass with the
   checks is host work), and then rests 1.1 s for the load reading. The
   timed pass had 2 warm-up frames, and they came before that reading.
2. **A burst from outside** in one run (`confirm2_m04`, Gummy K = 10, T3):
   frames 233 to 328 of 714, about 1 s, up to 26 ms, at frame numbers that
   are calm in every other repetition. The host CPU load was 27%. The load
   check before and after a run cannot see such a burst.

**The same candidates in mode `timing`, three times, with the unchanged tool
`m0-4` (grid `ctimes`):** the frame time only. The spread between the three
runs is 0.1 to 0.5 ms. Rubber fails by 0.01 ms in its worst run.

<!-- table:ctimes -->
| preset | K | damping (1/s) | r_q (mm) | test | runs | one-frame max, best to worst run (mm) | depth, best to worst run (mm) | `I_self`, worst | `sim_p99`, best to worst run (ms) | failed in any run | passes in every run |
|---|---|---|---|---|---|---|---|---|---|---|---|
| jelly | 10 | 0 | 20 | T1 | 3 | - | 0.00 to 0.00 | 0 | 5.81 to 6.18 | - | **yes** |
| jelly | 10 | 0 | 20 | T2 | 3 | - | 0.00 to 0.00 | 0 | 6.77 to 7.04 | - | **yes** |
| jelly | 10 | 0 | 20 | T3 | 3 | - | 0.00 to 0.00 | 0 | 9.08 to 9.27 | - | **yes** |
| jelly | 10 | 1 | 20 | T1 | 3 | - | 0.00 to 0.00 | 0 | 5.84 to 6.14 | - | **yes** |
| jelly | 10 | 1 | 20 | T2 | 3 | - | 0.00 to 0.00 | 0 | 6.57 to 6.81 | - | **yes** |
| jelly | 10 | 1 | 20 | T3 | 3 | - | 0.00 to 0.00 | 0 | 8.16 to 8.45 | - | **yes** |
| gummy | 9 | 0 | 20 | T1 | 3 | - | 0.00 to 0.00 | 0 | 5.37 to 5.59 | - | **yes** |
| gummy | 9 | 0 | 20 | T2 | 3 | - | 0.00 to 0.00 | 0 | 6.19 to 6.30 | - | **yes** |
| gummy | 9 | 0 | 20 | T3 | 3 | - | 0.00 to 0.00 | 0 | 8.66 to 8.78 | - | **yes** |
| gummy | 10 | 0 | 20 | T1 | 3 | - | 0.00 to 0.00 | 0 | 5.67 to 6.05 | - | **yes** |
| gummy | 10 | 0 | 20 | T2 | 3 | - | 0.00 to 0.00 | 0 | 6.64 to 6.88 | - | **yes** |
| gummy | 10 | 0 | 20 | T3 | 3 | - | 0.00 to 0.00 | 0 | 9.09 to 9.45 | - | **yes** |
| gummy | 10 | 1 | 20 | T1 | 3 | - | 0.00 to 0.00 | 0 | 5.55 to 9.03 | - | **yes** |
| gummy | 10 | 1 | 20 | T2 | 3 | - | 0.00 to 0.00 | 0 | 6.46 to 7.01 | - | **yes** |
| gummy | 10 | 1 | 20 | T3 | 3 | - | 0.00 to 0.00 | 0 | 7.93 to 8.43 | - | **yes** |
| rubber | 15 | 1 | 20 | T1 | 3 | - | 0.00 to 0.00 | 0 | 7.33 to 7.80 | - | **yes** |
| rubber | 15 | 1 | 20 | T2 | 3 | - | 0.00 to 0.00 | 0 | 8.08 to 8.38 | - | **yes** |
| rubber | 15 | 1 | 20 | T3 | 3 | - | 0.00 to 0.00 | 0 | 9.54 to 10.01 | sim_p99 | no |

| preset | K | damping (1/s) | every test passes in every run |
|---|---|---|---|
| jelly | 10 | 0 | **yes** |
| jelly | 10 | 1 | **yes** |
| gummy | 9 | 0 | **yes** |
| gummy | 10 | 0 | **yes** |
| gummy | 10 | 1 | **yes** |
| rubber | 15 | 1 | no |
<!-- /table:ctimes -->

**Is a frame slower in play, where the GPU rests between frames?**
(`scripts/m0_measure.py paced`, Gummy, K = 10, five repetitions each way, in
turn, quiet GPU.)

| Test | Back to back: median / p99 | One frame every 16.67 ms: median / p99 |
|---|---|---|
| T3 | 5.63 / 10.75 ms | 5.77 / 9.19 ms |
| T2 | 4.68 / 7.64 ms | 4.99 / 7.54 ms |

A frame at the pace of play costs 2 to 7% more at the median and no more at
p99 in this measurement. **The cross-model review found that this
measurement hides a cost** (section 13): the two ways run in turn in one
loop, so each inherits the GPU state of the other. In its last 60 frames
the paced T2 run costs 37 to 40% more (the GPU clocks down at about 27%
duty). So play at 60 Hz may pay a part of the start effect in every frame.
M1 measures it without the alternation (`docs/M1_RESULTS.md`).

**The tool change (`m0-5`).** `timed_pass` now runs `WARM_AFTER_IDLE` = 60
frames that are not timed between the load reading and the first timed
frame (twice the 28 frames that were measured). No timed frame is left out:
each of the six timed repetitions holds the whole test with every impact
frame, and p99 is over all of them. Each result records
`warm_after_idle_frames`. This is a fix of the measurement, not a change of
the solver, and I did not count it as an attempt.

**Then, tool `m0-5` (folders `confirm1` to `confirm3`), the same six
candidates, every gate and the frame time, three runs. The start ratio is
0.99 to 1.01.**

<!-- table:confirm -->
| preset | K | damping (1/s) | r_q (mm) | test | runs | one-frame max, best to worst run (mm) | depth, best to worst run (mm) | `I_self`, worst | `sim_p99`, best to worst run (ms) | failed in any run | passes in every run |
|---|---|---|---|---|---|---|---|---|---|---|---|
| jelly | 10 | 0 | 20 | T1 | 3 | 0.65 to 0.70 | 0.00 to 1.88 | 0 | 5.83 to 6.29 | - | **yes** |
| jelly | 10 | 0 | 20 | T2 | 3 | 0.14 to 0.14 | 0.00 to 0.00 | 0 | 6.67 to 7.16 | - | **yes** |
| jelly | 10 | 0 | 20 | T3 | 3 | 1.72 to 1.75 | 0.00 to 0.56 | 0 | 9.14 to 9.38 | - | **yes** |
| jelly | 10 | 1 | 20 | T1 | 3 | 0.52 to 0.56 | 0.00 to 0.06 | 0 | 5.83 to 6.09 | - | **yes** |
| jelly | 10 | 1 | 20 | T2 | 3 | 0.12 to 0.12 | 0.00 to 5.06 | 0 | 6.69 to 6.95 | depth | no |
| jelly | 10 | 1 | 20 | T3 | 3 | 0.97 to 1.01 | 1.33 to 1.56 | 0 | 8.26 to 8.34 | - | **yes** |
| gummy | 9 | 0 | 20 | T1 | 3 | 1.02 to 2.02 | 4.63 to 4.83 | 0 | 5.34 to 5.81 | - | **yes** |
| gummy | 9 | 0 | 20 | T2 | 3 | 0.69 to 0.76 | 0.00 to 0.00 | 0 | 5.77 to 6.34 | - | **yes** |
| gummy | 9 | 0 | 20 | T3 | 3 | 2.22 to 2.31 | 2.31 to 2.57 | 0 | 8.89 to 9.19 | - | **yes** |
| gummy | 10 | 0 | 20 | T1 | 3 | 0.89 to 1.06 | 2.04 to 2.09 | 0 | 5.72 to 6.15 | - | **yes** |
| gummy | 10 | 0 | 20 | T2 | 3 | 0.59 to 0.67 | 0.00 to 0.00 | 0 | 6.55 to 10.05 | sim_p99 | no |
| gummy | 10 | 0 | 20 | T3 | 3 | 1.55 to 1.70 | 0.84 to 2.74 | 0 | 9.02 to 9.57 | - | **yes** |
| gummy | 10 | 1 | 20 | T1 | 3 | 1.09 to 1.53 | 0.99 to 1.14 | 0 | 5.77 to 6.11 | - | **yes** |
| gummy | 10 | 1 | 20 | T2 | 3 | 0.65 to 0.67 | 0.00 to 0.00 | 0 | 6.59 to 6.70 | - | **yes** |
| gummy | 10 | 1 | 20 | T3 | 3 | 1.18 to 1.23 | 1.21 to 1.27 | 0 | 7.85 to 8.51 | - | **yes** |
| rubber | 15 | 1 | 20 | T1 | 3 | 0.60 to 0.66 | 0.04 to 0.07 | 0 | 7.31 to 7.65 | - | **yes** |
| rubber | 15 | 1 | 20 | T2 | 3 | 0.21 to 0.22 | 0.00 to 0.00 | 0 | 8.18 to 8.64 | - | **yes** |
| rubber | 15 | 1 | 20 | T3 | 3 | 2.60 to 2.69 | 0.32 to 0.36 | 0 | 9.64 to 9.83 | - | **yes** |

| preset | K | damping (1/s) | every test passes in every run |
|---|---|---|---|
| jelly | 10 | 0 | **yes** |
| jelly | 10 | 1 | no |
| gummy | 9 | 0 | **yes** |
| gummy | 10 | 0 | no |
| gummy | 10 | 1 | **yes** |
| rubber | 15 | 1 | **yes** |
<!-- /table:confirm -->

Four candidates pass every gate in every run. Two fail one run each, and
they are not chosen: Jelly with damping has a T2 depth of 5.06 mm in one run
(0.00 mm in the two others; the limit is 5 mm), and Gummy K = 10 with no
damping has a T2 `sim_p99` of 10.05 ms in one run (6.55 ms in its best
run).

### 8.4 The state of the gate `sim_p99`

| Attempt | Hypothesis and change | Result |
|---|---|---|
| 1 | The flight frames pay for DAT refreshes because the body moves in the solver's frame. Change: the co-moving frame (section 4.4). | Kept. Flight frames 15.0 to 7.3 ms in the profile. |
| 2 | The impact frames pay for refreshes that a better frame rule removes. Change: `"midrange"`. | False at r_q 20 mm (section 8.1). Not kept. The `m0-4` confirmation runs failed and count for this attempt (ruling). |
| 3 | The failed runs pay for a GPU that rested before the timed pass, not for the solver. Change: the warm-up of the timed pass after its load reading (`m0-5`). | Kept. Jelly and Gummy pass in every clean run of both sessions. Rubber does not (10.01 ms in `ctimes2`, 10.03 ms in the `m0-4` repetitions after the first). |
| Not attempts | r_q 20 mm and the damping (search axes of section 11), fix M1 (ruling). | |

One attempt is left. It is used in M1 (a cheaper refresh).

The gate passes for Jelly and Gummy with 0.6 to 1.5 ms to spare in this
session, and the candidates with no damping are 0.6 to 0.8 ms under the
limit (Jelly reached 9.94 ms in the review's runs). That is a thin
margin: the first wall-hit frame of T3 costs 8 to 10 ms in every repetition,
and one burst from another program in a run fails that run. M1 adds the
room, the coupling and the props to the same frame.

Candidates if the margin must grow, not started:

| Candidate | What |
|---|---|
| A cheaper refresh | Each refresh rebuilds two 64^3 hash tables (a 1 MiB clear and a prefix sum over 262,144 counters each). 32^3 is enough for 3,052 faces and 4,500 edges, and drops no pair. A vendor patch. First measure the cost of one refresh by kernel. With 3.2 detections a substep at the wall, this is the largest term: self-contact detection is 30% of the wall-hit frames in the stage profile (section 10). |
| The frame on the GPU on every substep | Removes the host read and the lag of the frame inside an impact frame. After the result of attempt 2 the expected gain is small. |
| Less host work in `Sim.step` | A read, a copy and five tensor operations a frame: flight frames cost 0.6 ms more than rest frames, and only 0.2 ms of that is detections. |

Not remedies: another dt (only 1/300 s passes), a K below what the gates
allow, `predictor_gravity` off (fixed by section 7 of the specification), or
leaving the frames of an impact out of p99 (ruled out).

## 9. Chosen settings

Every number of this section is from the final path. The gate numbers are
the worst of the three `confirm` runs with tool `m0-5` (section 8.3).

| | Value |
|---|---|
| dt | 1/300 s (5 substeps a rendered frame) |
| r_q | 20 mm |
| Contact radii | body 2 mm, self 2 mm: the released values, one value for all presets |
| Contact filter | one ring (section 4.3) |
| Body-contact stiffness | 1e4, every preset |
| Self-contact stiffness | 1e3, every preset |
| Step-scale floor | 1e-6 m (section 4.1) |
| Co-moving frame | on, rule `"mean"`, chosen once a rendered frame, capped at 14.4 m/s (section 4.4) |
| Refresh speed and formula `v_max` | 2.55 m/s, and `v_max` = (8 + K) x 2.55 m/s |

| Preset | `K_base` | Damping | `K_burst` | Formula `v_max` | One-frame error T1 / T2 / T3 (limit 3 mm) | Depth T1 / T2 / T3 (limit 5 mm) | `I_self` | `sim_p99` T1 / T2 / T3 (limit 10 ms) |
|---|---|---|---|---|---|---|---|---|
| Jelly (25 kPa) | 10 | 0 /s | 18 | 45.9 m/s | 0.70 / 0.14 / 1.75 mm | 1.88 / 0.00 / 0.56 mm | 0 | 6.29 / 7.16 / **9.38** ms |
| Gummy (80 kPa) | 10 | 1 /s | 22 | 45.9 m/s | 1.53 / 0.67 / 1.23 mm | 1.14 / 0.00 / 1.27 mm | 0 | 6.11 / 6.70 / **8.51** ms |
| Rubber (200 kPa) | 15 | 1 /s | 25 | 58.6 m/s | 0.66 / 0.22 / 2.69 mm | 0.07 / 0.00 / 0.36 mm | 0 | 7.65 / 8.64 / **9.83** ms |
| Dough (400 kPa) | none | - | - | - | T3 fails up to K = 25 (3.21 mm) | passes | 0 | over 10 ms from K = 18 |

**Ruling: Rubber is not valid at 10 ms.** Its row is the worst of the three
`confirm` runs of this session (9.83 ms), and two other clean readings are
over the limit (10.01 ms in `ctimes2`, 10.03 ms in the `m0-4` repetitions
after the first; the mean of 11 clean runs is 9.72 ms). The worst run
decides. The row stays as the candidate for attempt 4. Dough is removed.

Each value is the worst of the three runs. The spread between the three runs
of a chosen setting: `sim_p99` of T3 9.14 to 9.38 ms (Jelly), 7.85 to
8.51 ms (Gummy), 9.64 to 9.83 ms (Rubber). One-frame error of T3 1.72 to
1.75, 1.18 to 1.23 and 2.60 to 2.69 mm. The T1 depth of Jelly is 0.00 to
1.88 mm: a depth is one vertex at one substep, and it changes most between
runs. Against the reference, the T1 bounce height, rest height and wobble
time differ by 2.0 / 0.1 / 3.1% (Jelly), 6.8 / 0.5 / 5.0% (Gummy) and
7.2 / 0.1 / 0.0% (Rubber) in the run of `final`; the limit is 20%.

The other valid setting of Gummy is K = 9 with no damping (worst `sim_p99`
9.19 ms). It is not chosen: its T1 depth is 4.63 to 4.83 mm against 5 mm and
its T3 one-frame error is 2.31 mm. **The damping of 1 /s on Gummy** is
accepted by the orchestrator as a solver setting for now, because M1 needs
the margin. It is not a feel choice (it takes about 18% of the speed in
0.2 s of flight): remove it as soon as the frame budget allows (section 13).

**T3 in the world frame (review S2), grid `world`, and with a spin, grid
`spin`:**

<!-- table:s2 -->
| run | preset | test | K | r_q (mm) | frame | spin (rad/s) | gates passed | gates failed | one-frame max (mm) | depth (mm) | `I_self` | inverted tets | launch held | largest speed (m/s) | finite |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| spin | jelly | T3 | 10 | 20 | mean | 38.9 | depth, finite, i_self, k_ref, launch_speed, one_frame, step_scale, v_max | speed_held | 1.72 | 0.04 | 0 | 7 | False | 16.4 | True |
| spin | gummy | T3 | 10 | 20 | mean | 38.9 | depth, finite, i_self, k_ref, launch_speed, one_frame, step_scale, v_max | speed_held | 2.13 | 0.00 | 0 | 0 | False | 16.3 | True |
| spin | rubber | T3 | 15 | 20 | mean | 38.9 | depth, finite, i_self, k_ref, launch_speed, step_scale, v_max | one_frame, speed_held | 3.27 | 0.25 | 0 | 0 | False | 16.3 | True |
| world | jelly | T3 | 10 | 20 | world | - | depth, finite, i_self, k_ref, launch_speed, one_frame, speed_held, step_scale, v_max | - | 1.63 | 0.82 | 0 | 3 | True | 9.8 | True |
| world | gummy | T3 | 10 | 20 | world | - | depth, finite, i_self, k_ref, launch_speed, one_frame, speed_held, step_scale, v_max | - | 1.19 | 0.00 | 0 | 0 | True | 8.5 | True |
| world | rubber | T3 | 15 | 20 | world | - | depth, finite, i_self, k_ref, launch_speed, one_frame, speed_held, step_scale, v_max | - | 2.61 | 0.39 | 0 | 2 | True | 8.5 | True |
<!-- /table:s2 -->

- World frame: every gate passes on the three presets. The launch speed is
  held (8.37 to 8.47 m/s in the first frame of 8.5 m/s), `I_self` is 0, the
  depth is 0.00 to 0.82 mm and every run is finite. So DAT does allow
  8.5 m/s at these settings without the frame. The one-frame error is 1.63,
  1.19 and 2.61 mm.
- Spin of 38.9 rad/s about the vertical axis with the throw (the farthest
  vertex moves at 8.5 m/s about the centre, 16.4 m/s in the world): every
  run is finite, `I_self` is 0 and the depth is at most 0.25 mm. The
  one-frame error is 1.72 mm (Jelly), 2.13 mm (Gummy) and **3.27 mm
  (Rubber, over the limit of 3 mm)**. Jelly has 7 inverted tets at the peak.
  The check "launch speed held" reads False in these runs and says nothing
  here: it compares the speed of the centre (8.2 to 8.3 m/s) with the
  largest vertex speed of the launch (16.4 m/s). A fling at this spin is at
  the edge for Rubber at `K_base`.

**`K_burst`** (grid `burst`, T2 and T3, quiet GPU, tool `m0-5`): the highest
K with `sim_p99` at most 13.3 ms (0.8 x the hitch limit) and no frame over
16.67 ms on both tests. `sim_p99` of T2 / T3 in ms:

| K | Jelly | Gummy (damping 1 /s) | Rubber (damping 1 /s) | Dough (damping 1 /s) |
|---|---|---|---|---|
| 15 | 9.54 / 11.75 | 8.28 / 10.21 | 8.30 / 9.64 | 8.43 / 9.57 |
| 17 | 9.14 / 12.28 | 8.80 / 10.59 | 8.83 / 10.21 | 9.05 / 10.40 |
| 18 | 9.12 / **12.65** | 9.33 / 11.23 | 9.21 / 10.62 | 9.44 / 10.87 |
| 20 | 10.13 / 13.44 | 9.93 / 11.96 | 10.50 / 11.37 | 10.24 / 11.46 |
| 22 | 11.04 / 14.07 | 10.80 / **12.25** | 10.69 / 12.52 | 10.80 / 12.14 |
| 25 | 11.76 / 15.36 | 11.67 / 13.50 | 11.79 / **13.07** | 11.53 / 13.19 |
| 30 | 13.60 / 16.92 | 13.40 / 15.52 | 13.67 / 15.40 | 13.65 / 14.86 |
| 35 | 15.71 / 19.09 | 15.15 / 17.02 | 15.37 / 16.92 | 15.06 / 16.92 |
| 40 | 16.97 / 20.58 | 17.37 / 18.79 | 17.10 / 18.23 | 16.93 / 18.50 |
| 50 | 20.15 / 24.48 | 20.34 / 22.62 | 20.20 / 22.85 | 20.64 / 21.96 |

`K_burst` = 18 (Jelly), 22 (Gummy), 25 (Rubber). The first frame over
16.67 ms is at K = 25 (Jelly) and K = 30 (the others). From K = 50 every
frame is a hitch. The burst frames of play are the frames of an impact, and
a frame at `K_burst` is over the 10 ms of the M0 gate by design: the budget
of a burst is the hitch limit. Two runs of the first ladder were hit by
outside load (Rubber K = 20 T3: 13.56 ms with 5 frames up to 33.9 ms; Dough
K = 15 T2: 21.94 ms) and were measured again; the first results are kept in
`runs/sweeps/burst_outside_load/`.

## 10. Buffers, primitive extents (from the pass with a check after every substep)

Peaks over every finite run at dt 1/300 s of `search`, `refine`, `contact`
and `presets` (all presets that ran, K = 5 to 15):

| r_q | Test | Rows, vertex-triangle / edge-edge (peak) | Pairs, vertex-triangle / edge-edge (peak) | Largest primitive extent | Largest edge stretch |
|---|---|---|---|---|---|
| 10 mm | T1 | 19 / 25 | 4,024 / 9,608 | 27.3 mm | 1.72 |
| 10 mm | T2 | 16 / 20 | 2,922 / 6,661 | 23.7 mm | 1.39 |
| 10 mm | T3 | 32 / 51 | 6,580 / 17,257 | 78.2 mm | 6.94 |
| 15 mm | T1 | 39 / 51 | 21,156 / 53,596 | 27.2 mm | 1.72 |
| 15 mm | T2 | 25 / 34 | 18,693 / 47,562 | 23.7 mm | 1.39 |
| 15 mm | T3 | 55 / 92 | 22,838 / 58,980 | 47.1 mm | 3.73 |
| 20 mm | T1 | 54 / 79 | 37,317 / 93,128 | 27.1 mm | 1.71 |
| 20 mm | T2 | 45 / 60 | 33,916 / 84,825 | 23.7 mm | 1.39 |
| 20 mm | T3 | 88 / 165 | 41,885 / 106,366 | 47.1 mm | 3.73 |

- Reserve at r_q 20 mm (2 x the peak, section 12 item 1): rows 176 / 330,
  pairs 83,770 / 212,732. The solver's default row capacity is 256 / 512, and
  its pair buffers start small and grow.
- The rest extent of a surface triangle is 18.9 mm. The 78.2 mm extent and
  the stretch of 6.94 at r_q 10 mm are from a setting that fails (too few
  iterations at the wall hit). In the settings that pass, the largest extent
  is 47.1 mm (T3, the wall hit).
- With default buffers a run has 1 to 3 graph captures, 3 to 5 contact-grid
  rebuilds and 0 to 2 overflow fall-backs. With the reserve there is none in
  a timed frame (section 8).

**At the chosen settings** (the three `confirm` runs, tool `m0-5`), the peak
over the three presets:

| Test | Rows, vertex-triangle / edge-edge | Pairs, vertex-triangle / edge-edge | Largest primitive extent | Largest edge stretch | Largest speed |
|---|---|---|---|---|---|
| T1 | 54 / 80 | 37,190 / 92,851 | 26.5 mm | 1.69 | 4.6 m/s |
| T2 | 45 / 58 | 33,918 / 84,829 | 23.7 mm | 1.39 | 1.3 m/s |
| T3 | 90 / 176 | 41,406 / 105,254 | 51.0 mm | 3.49 | 10.8 m/s |

The reserve (2 x the peak) is 180 / 352 rows and 82,812 / 210,508 pairs. The
default capacities of the solver (256 / 512 rows, 131,072 / 262,144 pairs)
hold the peaks, so at r_q 20 mm a run with default buffers has no capture,
rebuild or overflow after its first frame either.

**Stage profile** (`runs/m0/profile_mean.json`; Gummy, K = 10, r_q 20 mm;
the shares are from the host path, where each stage can be timed, and the
frame time is from the captured graph):

| Stage | Dense contact (T2, hold) | Fast flight and wall hits (T3) | First wall hit (T3, 9 frames) |
|---|---|---|---|
| Graph frame, median | 4.59 ms | 6.27 ms | 9.37 ms |
| Detections a substep | 0.04 | 1.30 | 3.24 |
| DAT truncation | 28% | 24% | 22% |
| Energy gradient | 26% | 20% | 17% |
| Network | 19% | 15% | 12% |
| Accept and bookkeeping | 13% | 11% | 8% |
| Collider query | 7% | 8% | 6% |
| Self-contact detection | 0.3% | 16% | **30%** |
| Other (Python, finish, prepare) | 8% | 6% | 5% |

**Recapture** (`runs/m0/recapture.json`, Gummy at the chosen setting, 10
times each; the GPU was quiet at the start by `gpu_quiet.py`: 3%, 2.7 GiB.
The file says "not clean" because its own load reading was taken while this
process used the GPU):

| | Median | Largest |
|---|---|---|
| A normal frame | 4.70 ms | 6.39 ms |
| One graph capture | 12.5 ms | 18.3 ms |
| One contact-grid rebuild | 2.6 ms | 6.9 ms |
| A frame with a recapture | 20.0 ms | 25.9 ms |
| A frame with a grid rebuild (it also captures again) | 26.5 ms | 28.6 ms |

A recapture is one hitch of 20 to 29 ms: one frame over 16.67 ms. It is not
short enough to hide in a frame. The reserve keeps it out of play.

**Spike causes, with their frame times:**

| # | Cause | Frame time | Remedy |
|---|---|---|---|
| 1 | The first frame of a `Sim`: kernel load, three grid builds, a host detection and the first graph capture (`runs/m0/spikes.json`). | 116 ms in a new process, 27 ms for a second `Sim`. | It is the load, not play: capture before the first shown frame. |
| 2 | A graph recapture or a grid rebuild when a buffer grows. | 20 to 29 ms (the table above). | Reserve 2 x the peak. No such event is in any timed frame. |
| 3 | A GPU that has rested for more than a second: the next 28 frames. | 1.3 to 1.5 x: an impact frame of 8 to 10 ms becomes 11 to 18 ms (section 8.3). | Keep the solver stepping while the game is shown, also when nothing moves. M1 must test a pause and a resume. |
| 4 | The frames of an impact: a DAT refresh storm. | 8 to 10 ms against a median of 5.6 ms at K = 10 (T3 wall hit). No hitch at `K_base`. | r_q 20 mm and damping are in. A cheaper refresh is the candidate (section 8.4). |
| 5 | A burst of another program on the GPU. | Up to 26 to 34 ms for about a second. | Outside the game. |

**The live `I_self` check** (`runs/m0/iself.json`, 3,052 surface triangles,
200 calls each, quiet GPU): 0.37 ms at the median for the rest shape (p99
0.89 ms) and 0.61 ms for the squashed shape (p99 0.79 ms).

## 11. T0: slump without pose springs

Grid `look` (Gummy, dt 1/300 s, K = 15, world frame, before the fixes of
section 4): Boop, upright, dropped 0.8 m, does not stay upright. It falls
flat: the bounding height goes from 0.400 m to 0.151 m. During the fall-over
there are 36 to 45 crossing pairs and 5 to 10 inverted tets at the peak (the
two-ring filter of that run). Section 17, "a soft solid at these stiffnesses
slumps without pose springs": **yes, fully**. Pose springs are needed to
stand.

**At the chosen settings (grids `t0` and `literal`, mode `physics`):**

<!-- table:t0 -->
| preset | test | K | r_q (mm) | launch (m/s) | `v_max` (m/s) | finite | depth (mm) | `I_self` | inverted tets | height start / end (m) | volume ratio | bounces | launch held | step scale |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| jelly | T0 | 10 | 20 | 0.00 | 45.9 | True | 0.00 | 0 | 2 | 0.400 / 0.143 | 0.9922 | - | - | ok |
| jelly | T3 | 10 | 20 | 39.02 | 45.9 | True | 250.00 | 571 | 6414 | 0.400 / 61.053 | 5.0922 | 19 | True | diverged |
| gummy | T0 | 10 | 20 | 0.00 | 45.9 | True | 0.00 | 0 | 2 | 0.400 / 0.152 | 0.9985 | - | - | ok |
| gummy | T3 | 10 | 20 | 39.02 | 45.9 | True | 250.00 | 781 | 6429 | 0.400 / 33.412 | 5.4049 | 22 | True | diverged |
| rubber | T0 | 15 | 20 | 0.00 | 58.6 | True | 0.47 | 0 | 0 | 0.400 / 0.153 | 0.9992 | - | - | ok |
| rubber | T3 | 15 | 20 | 49.85 | 58.6 | True | 250.00 | 594 | 6410 | 0.400 / 15.286 | 3.5101 | 15 | False | diverged |
<!-- /table:t0 -->

- T0: every preset falls flat. The bounding height goes from 0.400 m to
  0.143 m (Jelly), 0.152 m (Gummy) and 0.153 m (Rubber). The runs are clean:
  `I_self` 0, depth at most 0.47 mm, at most 2 inverted tets at the peak,
  volume within 0.8%.
- **The literal throw of T3 at 0.85 x the formula `v_max` fails on every
  preset** (39.0 m/s at K = 10, 49.9 m/s at K = 15): the step scale
  diverges, the body crosses itself (571 to 781 crossing pairs), about half
  of its tets invert, it goes through the wall, and its volume grows 3.5 to
  5.4 times. It is information, not a gate: the gated T3 launches at
  8.5 m/s. It says that the formula `v_max` is not a speed that the game can
  use. The frame moves at most at 14.4 m/s (section 4.4), and above that the
  body moves in the frame at the rest of its speed. The speed cap of
  section 7 of the specification must stay well under the formula value;
  where the true limit is between 8.5 and 39 m/s is not measured.

## 12. The GPU runs of the final path, in order

The owner's rule (2026-12-07): every GPU job yields when another program
loads the GPU. One job at a time, each through the detached wrapper. Every
job can be stopped and started again with the same command: finished runs
are skipped. `W` stands for
`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1`,
`B` for `python scripts/bench_sweep.py`, `Y` for
`--supervise --yield-gpu --wait-clean 900 --chunk 3` (no frame time: the job
waits for a quiet GPU before each chunk of 3 runs), `Q` for
`--supervise --require-clean --wait-clean 900 --chunk 3` (frame time: a
result taken under load is refused), and `G` for
`python scripts/gpu_quiet.py --wait 1800 &&` (in front of a job that cannot
wait by itself).

| # | Job | Command | Runs | Result |
|---|---|---|---|---|
| 1 | The test suite and the vendor check. | `W -Name tests -Command "G python -m pytest tests/physics -q; python scripts/verify_vendor.py"` | 144 tests | 144 passed, clean (again at the end, with the final code) |
| 2 | `frame`: the radius and attempt 2. | `W -Name frame -Command "B --grid frame Q"` | 18 | section 8.1 |
| 3 | The stage profile for `mean` and `midrange`. | `G python scripts/m0_measure.py profile --set filter_rings=1 --set body_contact_stiffness=10000 --set query_radius=0.02 --set iterations=10 --name profile_mean`, and the same with `--set frame_velocity=midrange --name profile_midrange` | 2 | sections 8.1 and 10 |
| 4 | `final` and `times`: every gate and the frame time around `K_base`, damping 0 and 1 /s. | `W -Name final -Command "B --grid final Y; B --grid times Q"` | 204 | section 8.2 |
| 5 | `confirm`, three times (tool `m0-4`, kept as `confirm1_m04` to `confirm3_m04`). | `W -Name confirm -Command "B --grid confirm --name confirm1 Q; ..."` | 54 | section 8.3 |
| 6 | `ctimes`, three times: the candidates in mode `timing`. | `W -Name ctimes -Command "B --grid ctimes --name ctimes1 Q; ..."` | 54 | section 8.3 |
| 7 | The pace of play against back to back. | `G python scripts/m0_measure.py paced <Gummy K = 10> --name paced_gummy_t3`, and with `--test T2` | 2 | section 8.3 |
| 8 | `confirm`, three times (tool `m0-5`). | as 5 | 54 | sections 8.3 and 9 |
| 9 | `world`, `spin`, the floor check. | `W -Name rest -Command "B --grid world Y; B --grid spin Y; G python scripts/m0_measure.py floor <chosen --set values>"` | 8 | sections 9 and 4.1 |
| 10 | `burst`. | `B --grid burst Q` | 80, and 2 again | section 9 |
| 11 | `t0`, `literal`. | `B --grid t0 Y; B --grid literal Y` | 6 | section 11 |
| 12 | Recapture, spikes, the live `I_self` check. | `G python scripts/m0_measure.py recapture <chosen --set values>`, `spikes`, `iself` | 3 | section 10 |

`<chosen --set values>` for Gummy: `--set filter_rings=1 --set
body_contact_stiffness=10000 --set query_radius=0.02 --set iterations=10
--set damping_rate=1.0`.

Configurations on the final path: 18 (`frame`) + 204 (`final`, `times`: 34
settings x 3 tests x 2 modes) + 162 (`confirm` twice and `ctimes`, 6
candidates x 3 tests x 3 runs each) + 6 (`world`, `spin`) + 82 (`burst`) + 6
(`t0`, `literal`) = 478 runs. Valid settings: 10 of the 34 of `final` on one
run (Jelly 4, Gummy 5, Rubber 1; the others fail a gate), and 4 of the 6
candidates in every one of three runs. The runs of the search before the
review are evidence only (sections 5 to 7).

## 13. For the orchestrator, and the handover to M1

Decided by the orchestrator on 2026-12-06 (recorded here so that the document
stands alone): the step-size rule of section 4.2 is confirmed with its two
additions; r_q is a search axis; fix M1 is not an attempt; attempt 2 is the
`"midrange"` frame; no gate changes, dt stays 1/300 s, no impact frame is
left out of p99.

The items that were open at the end of M0, each with the orchestrator's
ruling of 2026-12-06 (the ruling at the top of this document decides):

| # | Ruling |
|---|---|
| 1 | The `m0-4` runs count as a failed attempt. The warm-up (`m0-5`) is attempt 3 of 4 and is a fix of the measurement. |
| 2 | Valid at 10 ms: Jelly (K = 10, no damping) and Gummy (K = 10, damping 1 /s). Rubber is not valid at 10 ms. It returns if attempt 4 puts it under 10 ms on the M0 proxies in three runs. |
| 3 | Damping 1 /s is accepted as a solver setting for now. Remove it when the frame budget allows. |
| 4 | Dough is removed. It returns only if a setting passes the same gates. |
| 5 | The speed cap is a measured one: 8.5 m/s until M1 finds the highest launch speed that passes every T3 gate in three runs, per preset. |
| 6 | The floor check stays recorded as failed (0.39 and 0.43 mm against 0.3 mm). It is a check of the step-2 review, not a gate of the specification. The limit stays. |
| 7 | The spin result of Rubber stays recorded. |
| 8 | Stands. |

A finding of the review for M1: the `paced` measurement of section 8.3
alternates the two ways in one loop, and that hides a cost. At a 60 Hz pace
with resting frames (about 27% duty) the GPU clocks down and a frame costs
37 to 40% more, and the first T3 wall hit after a rest of 1.1 s costs 14.5
to 17.2 ms. The statement of section 8.3, "a frame at the pace of play
costs 2 to 7% more", is therefore not safe. M1 settles the frame time in
play first (`docs/M1_RESULTS.md`).

The items as they were written before the ruling:

1. **Which confirmation runs count for `sim_p99`** (section 8.3). With tool
   `m0-4` in mode `full` every candidate fails it in at least one run. With
   the timed pass warmed again after its load reading (`m0-5`), and in mode
   `timing` with the unchanged tool, Jelly, Gummy and Rubber pass in every
   run (Rubber fails `ctimes` by 0.01 ms in one run and passes `confirm`).
   I read the gate from the runs without the start effect, because the
   paced measurement shows that play does not pay it in every frame. If that
   reading is not accepted, the gate has failed after attempt 2 and the
   cross-model review comes before attempt 3.
2. **The margin is thin.** 0.2 ms (Rubber), 0.6 ms (Jelly) and 1.5 ms
   (Gummy) under 10 ms, on Boop alone with a floor and four walls. M1 adds
   props and the coupling to the same frame. Each collider part costs time
   in every substep (T1 with 1 part against T3 with 6 parts at rest: 5.3
   against 5.8 ms in the search, on a loaded GPU).
3. **Damping 1 /s on Gummy and Rubber** is what makes them pass with margin
   (Gummy) or at all (Rubber). It is mass-proportional: it also slows free
   flight, about 18% of the speed over 0.2 s. It is a feel decision as much
   as a solver setting. Gummy has a valid setting with no damping (K = 9,
   worst `sim_p99` 9.19 ms, T1 depth 4.83 mm of 5).
4. **Dough does not pass at 10 ms.** Its T3 one-frame error needs more than
   K = 25, which costs 13 ms and more. Three presets survive, so no fallback
   was needed for the gate. Dough needs another answer in M1 (the 2.2K mesh,
   a later frame-time limit, or no Dough).
5. **The formula `v_max` is not a usable speed** (section 11): the literal
   throw at 39 to 50 m/s breaks the body. The speed cap of the game must be
   set from a measured limit, not from the formula.
6. **The floor check as worded (review S4) fails on one T3 state**, and the
   diagnostic puts the cause on the upstream floor (section 4.1). I did not
   change the limit.
7. **A fling at 38.9 rad/s** puts Rubber's one-frame error at 3.27 mm
   (section 9). Reported, not gated.
8. Vendor patch (the step-scale floor), the one-ring contact filter, the
   co-moving frame and dt = 1/300 s stand as in sections 4 and 5.

### Handover to M1: the co-moving frame

The solver state is in a moving frame: world position = `Sim.state.positions`
+ offset, world velocity = `Sim.state.velocity` + frame velocity
(`Sim.frame`, `physics/frame.py`). M1 code must keep to these rules.

**Reads.**

- Read world values through `Sim.positions`, `Sim.velocity`,
  `Sim.kinetic_energy()`, `Sim.max_speed()` and `Sim.snapshot()`. Never read
  `Sim.state` for a world value.
- Primitive extents, stretch and any difference of two positions are the
  same in both frames.

**Writes and inputs: every input that holds a position or a velocity gets
the frame shift of its substep.** The offset changes in every substep while
the frame moves (`MovingFrame.advance` gives the offsets of a batch).

- The analytic room planes of `GameEnergy`: plane position minus the offset
  of the substep.
- Props: their positions minus the offset, and their velocities minus the
  frame velocity (the friction needs the velocity of the surface relative to
  the body, which is the same in both frames only if both are shifted).
- The MuJoCo prop poses that the coupling reads and writes: world values on
  the MuJoCo side, shifted on the solver side, in each substep.
- Grab targets and pin targets (`Control.pin_targets`): target minus offset.
  A target velocity: minus the frame velocity.
- Force fields that depend on velocity (wind, drag): they must use the world
  velocity, solver velocity + frame velocity.
- Every velocity write. A throw sets a world velocity: write through
  `Sim.set_state` (it resets the frame), or subtract the frame velocity.
- **The rollback of section 12 item 3 ("halve velocity") must halve the
  WORLD velocity.** Halving `Sim.state.velocity` halves only the velocity
  relative to the frame: a flying body would keep its speed. Restore through
  `Sim.set_state` with the halved world velocity.
- Snapshots for the tangle rollback (section 12 item 2) hold world values
  (`Sim.snapshot`), and `Sim.set_state` restores them.

**Speeds.**

- The speed cap of section 7 and the runaway check `1.5 * v_max` of section
  12 item 3 use the world speed. That is the safe side for the player, but
  with the frame on it does not bound the speed that DAT sees, which is the
  speed relative to the frame. A grab or a fling makes a high relative speed
  at a low speed of the centre (the `spin` run of section 12 measures one).
- The frame itself never moves faster than 14.4 m/s at dt 1/300 s (section
  4.4). Above that the body moves in the frame at the rest of its speed, and
  pays for it in DAT refreshes.

**When the frame is chosen.** Only at the start of a rendered frame
(substep index a multiple of 5). Code that steps the solver must go through
`Sim.step` or `Sim.advance_frame`. A frame velocity that M1 would change at
another moment breaks the rule that every path runs the same dynamics.

**The settings are frozen in the captured graph** (fact 7): the step-scale
floor too. It is read when the graph is captured.

## 14. Section 17: what M0 has settled so far

| Assumption | Result |
|---|---|
| CUDA and Warp graph capture work in WSL2 on this PC. | Yes (step 1, golden rollout). |
| About 30 solver iterations fit in a 12 ms frame at about 3K vertices. | More than that: 50 iterations a frame (K = 10, 5 substeps) take 5.6 ms at the median and 8.5 to 9.4 ms at p99, and 75 a frame (K = 15) take 7.1 and 9.8 ms. About 100 a frame fit in 10 ms at rest, not in an impact frame. |
| The released checkpoint converges on a chunky limbed solid in few iterations. | Search evidence: yes for Jelly and Gummy (K = 10 a substep, 50 a frame). Final path: Jelly and Gummy at K = 10, Rubber at K = 15 with a damping of 1 /s. Dough does not converge at the wall hit up to K = 25. |
| dt of 1/180 s or 1/120 s holds with DAT and contact. | Runs clean, fails the convergence gate. dt = 1/300 s. |
| A large r_q buys speed without breaking the frame gate in dense contact. | The physics gates pass at 20 mm and the formula `v_max` is 45.9 m/s at K = 10. The frame gate passes at 20 mm and fails at 10 and 15 mm (T3 12.7 and 10.6 ms): the large radius is what makes it pass. The formula speed itself is not reachable (section 11). |
| The spikes in Table 4 have a cause you can remove. | Preallocation removes every capture, rebuild and overflow from timed frames. The impact frames remain: a DAT refresh storm (section 8). Five causes with their frame times are in section 10. |
| A soft solid at these stiffnesses slumps without pose springs. | Yes: it falls flat (section 11). |
| A detached WSL job survives. | Yes (step 1, and every sweep of step 2). |
| A graph recapture is short enough to hide. | No: a frame with a recapture takes 20 to 29 ms (section 10). The reserve keeps recaptures out of play. |
