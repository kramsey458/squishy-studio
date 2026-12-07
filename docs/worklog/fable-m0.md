# Fable work log: M0 step 1 (environment and tools)

Owner: Fable (physics, CUDA, systems). Read this file first on resume.
All paths are relative to the project root, or to the WSL home (`~`).

## How to enter the environment

Inside WSL (`wsl.exe -d Ubuntu`), from the project root:

```bash
source scripts/env.sh      # sets SQUISHY_ENV, SQUISHY_CACHE, kernel caches, PYTHONPATH
python -m pytest tests/physics -q
```

- Environment: `~/squishy-studio-env` (uv virtual environment, Python 3.14.8).
- Bulk data and kernel caches: `~/squishy-studio-cache/`.
- Upstream clone used for vendoring: `~/squishy-studio-cache/upstream/nedo`.

## Status

| Step | State |
|---|---|
| 1 GPU check | done |
| 2 Vendor NeDO | done, verified against the upstream clone |
| 3 Authors' environment | done, exactly as pinned |
| 4 Golden rollout | done: CUDA and Warp graph capture work in WSL2 |
| 5 Ten-minute detached job | **passed** (attempt 2) |
| 6 MuJoCo and the rest | done, golden metrics reproduce |
| 7 Tools 1 to 4 | done, with tests |
| 8 Step 2 preparation | done: sweep runner, proxies T0 to T3, Boop loader. Sweep not run. |

Tests (`python -m pytest tests/physics -q`, GPU before: 2469 MiB, 8%):
**89 passed, 0 failed, 0 skipped**, 77 s. Per file: intersections 19,
inverted tets 9, frame timer 8, reference 11, golden 8, meshes 12, scenes 9,
bench 13. `python scripts/prepush_scan.py --all`: clean.

Open points for the orchestrator:

- The PC restarted three times without a clean shutdown (see below).
- `tests/__init__.py` (empty) is mine but outside my listed folders. It must
  stay: without it pytest puts `tests/` on the import path and
  `tests/physics` hides the `physics` package.
- `NOTICE` needs the NeDO credit (Apache-2.0, `zhojyu/nedo` at `d858433`).
- No Boop asset exists yet: everything ran on a placeholder egg.

## 1. GPU check (2026-12-06)

`nvidia-smi` in WSL: NVIDIA GeForce RTX 4080 SUPER, 16376 MiB, driver 620.85.01
(KMD 621.47), CUDA UMD 13.5. At the first check 3168 MiB was in use and
utilisation was 33% (desktop activity, more than the 2.2 GB idle figure).
WSL kernel 6.6.87.2, Ubuntu 26.04.1, 8 CPUs, 15 GB RAM. No `gcc`, no `uv`,
no `conda` in the distribution at the start.

## 2. Vendor NeDO

- `git archive d858433` of `zhojyu/nedo` (full hash
  `d8584335350e9171096d852378e55f47f60b82b8`) extracted to `third_party/nedo/`.
- 53 files. `assets/teaser.jpg` left out (a picture, not needed). No `.git`.
- `LICENSE` sha256 `c71d239d...`, checkpoint `checkpoints/2026-12-05.pt`
  sha256 `2be06733...498f` (462,235 bytes), same as upstream.
- `third_party/nedo/PATCHES.md` lists every change.

## 3. Authors' environment

- Tool: `uv` installed at user level in `~/.local/bin` (no apt, no sudo).
- `scripts/setup_env.sh authors` installs `requirements/nedo-pinned.txt`
  (the exact pins of `third_party/nedo/environment.yml`).
- `scripts/env.sh` puts the Warp cache, the Triton cache and Python bytecode
  under `~/squishy-studio-cache/`.

### Installed (2026-12-06, `requirements/lock-authors.txt`)

Python 3.14.8, torch 2.14.1+cu126 (CUDA 12.6, `cuda.is_available()` True),
numpy 2.5.3, scipy 1.18.1, PyYAML 6.0.3, warp-lang 1.18.0+cu12 (CUDA Toolkit
12.9, driver 13.5), trimesh 5.1.1, triton 3.8.0 (a torch dependency).

Deviation: the distribution has no C compiler and Triton builds C launchers
at run time (`RuntimeError: Failed to find C compiler`). Fix without apt:
`requirements/toolchain.txt` installs the `ziglang` wheel (0.17.1), and
`setup_env.sh` writes `squishy-cc` / `squishy-c++` wrappers (`zig cc`) into
the environment. `env.sh` exports `CC`/`CXX` to them when unset.

Warp builtins: `wp.mesh_query_aabb`, `wp.mesh_query_aabb_next` and
`wp.intersect_tri_tri` are in the builtin registry
(`warp._src.context.builtin_functions`). They are not module attributes
(`hasattr(wp, ...)` is False), which is normal: they resolve inside kernels.

## 4. Golden rollout

- Example data: the Dropbox link downloads automatically with `dl=1`
  (a zip that holds `nedo-examples.zip`, 308.7 MB, sha256 `1dc926a9...6885`).
  Extracted to `~/squishy-studio-cache/nedo-examples/` (never in the project).
- First run of the released example, unmodified `infer.py` and
  `examples/configs/squishy-ball.yaml` (`dat: true`, `cuda_graph: true`):
  **complete, 1200 of 1200 steps, 28 s wall including kernel compilation.**
  So CUDA works in WSL2 and Warp graph capture works (first row of section 17).
  Steady state about 10.1 ms per step (600 steps in 6.06 s, with metrics every
  30 steps) on the released ball (about 79K vertices). GPU before the run:
  2457 MiB in use, 7% utilisation (desktop only).
- The staging trick: `infer.py` resolves the data path relative to the
  config file, so the config files are copied unchanged to
  `~/squishy-studio-cache/golden/ws/nedo/` beside a link to the data.

### Golden metrics (3 runs each, `python scripts/golden_rollout.py --source all --repeat 3 --write`)

GPU before: 2612 MiB in use, 26% utilisation (desktop). All at the released
settings (fact 17). Saved every 10 steps (121 frames).

| Variant | Verts | First contact | Lowest centroid | Rebound apex | Final centroid | Final height | Wall |
|---|---|---|---|---|---|---|---|
| `infer` (unmodified `infer.py`, authors' ball) | 76,309 | 0.333 s | 0.0310 m | 0.0776 m | 0.0565 m | 0.159 m | 19 s |
| `released` (same scene through `physics.sim.Sim`) | 76,309 | 0.333 s | 0.0318 m | 0.0805 m | 0.0567 m | 0.162 m | 17 s |
| `procedural` (`tet_ball(levels=3)`) | 2,057 | 0.333 s | 0.0964 m | 0.350 m | 0.1352 m | 0.286 m | 1.9 s |

- The authors' ball is not a plain solid: radius range 0.071 to 0.151 m,
  180,988 tets, 140,828 surface faces. It crumples to about half its height.
  Run-to-run spread on it: final height up to 8.8 mm, rebound apex up to
  2.4 mm (GPU scatter order, chaotic crumple). The wrapper and `infer.py`
  agree inside that spread.
- Procedural ball: spread under 0.4 mm on every metric. Lowest point
  -4.85 mm: the coarse ball goes 4.85 mm into the ground at a 3.1 m/s impact
  with the released contact stiffness (near the 5 mm `depth` gate: a number
  for the M0 search).
- Tools on the rollouts: final state has 0 intersecting pairs and 0 inverted
  tets in all variants. **Frame 12 (t = 0.4 s, peak squash) of the released
  ball has 35 intersecting surface-triangle pairs** (kernel 35, brute force
  35). They are gone by frame 20. So the released settings (K = 15) do let a
  brief self-intersection through at a hard impact.

### Tool 1 finding: `wp.intersect_tri_tri` is wrong at small scale

Warp 1.18.0's builtin uses an absolute epsilon. On random triangles 3 mm
wide it reports 14,533 intersections where 5,708 are true (brute force), and
it reported 37,671 pairs on the authors' ball at rest (true: 0). At unit
scale it is exact. Fix: `tools/_intersection_kernels.py::tri_tri_normalised`
translates and scales each pair to unit size before the builtin. After the
fix: 0 disagreements with brute force on 4 x 20,000 random pairs at scales
0.5 mm, 3 mm, 1 m and 30 m.

## 5. Ten-minute detached job: passed

`scripts/run_detached.ps1 -Name tenminute -Command "bash scripts/heartbeat_job.sh 600"`.
Started 20:13:56 UTC by a shell call that returned at once. The job ran
608 s, wrote a line every 10 s, exit code 0 at 20:24:12 UTC, holder exit 0.
Other `wsl.exe` calls of mine ran during that time, so the distribution was
never without a session: the proof covers "outlives the starting shell", and
the design (the job is the foreground command of its own `wsl.exe`) covers
the rest.

Restart a job: run the same `run_detached.ps1` command again. Status:
`run_detached.ps1 -Name <name> -Status`. Files: `runs/jobs/<name>/`.

## 6. MuJoCo and the rest: golden metrics still reproduce

`bash scripts/setup_env.sh full` added `requirements/extra.txt`:
mujoco 4.1.0, pytest 9.2.0, websockets 17.4, psutil 7.2.2 (and their
dependencies). The four pinned packages did not move: Python 3.14.8, torch
2.14.1+cu126, numpy 2.5.3, warp-lang 1.18.0 (`requirements/lock-full.txt`;
`test_environment_is_the_authors_pin` guards it). No other Python version was
needed.

Golden check in the full environment: `scripts/golden_rollout.py --source all
--repeat 3 --write` ran again (GPU before: 3037 MiB, 2%) and
`tests/physics/test_golden.py` passes: the unmodified `infer.py`, the wrapper
on the authors' ball, and the procedural ball all reproduce their stored
metrics. Spread over 3 runs this time: authors' ball final height 7.4 mm
(`infer`) and 3.2 mm (wrapper), rebound apex up to 2.4 mm. Procedural ball:
under 0.9 mm on every metric. The released-ball tests therefore use
`max(default tolerance, 3 x stored spread)`. The procedural test uses the
default tolerances.

`scripts/verify_vendor.py`: 54 upstream files, 1 left out, 0 patched, checked
against the upstream clone: clean.

## 7. Tools 2 to 4

- **Tool 2** `tools/inverted_tets.py`: `InvertedTetCounter(rest, tets)
  .count(positions, active, threshold)` gives the count, the smallest volume
  ratio J and the worst tet. NumPy or torch input. NaN counts as inverted.
- **Tool 3** `tools/frame_timer.py`: `FrameTimer` puts
  `torch.cuda.synchronize()` at both ends of a frame. `summary()` gives
  `sim_p99`, p50, p95, max, `hitches` (frames over 16.67 ms),
  `hitches_per_600` and the worst frames. `stage(name)` gives a per-stage
  breakdown with CUDA events (profiling only).
- **Tool 4** `physics/reference.py`: `run_rollout`, `find_k_ref` (K from 60,
  doubling until one more doubling changes a one-frame result by less than
  0.3 mm RMS on every sampled state), `one_frame_error` (limit 3 mm; the
  strict reading: every state must pass; the pooled value is reported too),
  `trajectory_statistics` (first bounce height, wobble decay to 10%, resting
  height) and `compare_statistics` (20%, strict by default).

Decisions in tool 4 (spec is silent):

- *Optimizer history.* The network input has the last gradient and update
  (history length 1). A state sampled from a rollout has no history. Default:
  one warm frame from the state (it builds the history), then the state is
  put back with that history and the measured frame runs. `warm_frames=0`
  gives the cold start. Both are tested.
- *The reference of a candidate* keeps every setting of the candidate except
  `dt` (1/300 s) and K (`K_ref`). So its speed bound is never below the
  candidate's, and `r_q` and stiffness match.
- *One-frame gate* is read as: every sampled state within 3 mm.

Numbers on the placeholder egg (not Boop; released material; GPU before:
3370 MiB, 16%):

| Measure | Result |
|---|---|
| K_ref search, 309 vertices, 0.3 m drop | K = 60 to 120 changes 0.0023 mm: `K_ref` = 60 |
| One-frame error, max over states, warm start | K=2: 4.73 mm (fails). K=5: 2.75. K=15: 0.20. K=30: 0.032. K=60: 0.003 |
| Same, cold start | K=2: 2.06 mm. K=5: 2.02. K=15: 0.14. K=30: 0.027 |
| Reference against itself | 0.002 mm (GPU scatter order) |
| Floor penetration of the 309-vertex egg at K = 60 | 13.3 mm |

Proxies on the 2,057-vertex placeholder, released settings (K = 15,
`dt` 1/300, `r_q` 5 mm). These are **not** benchmark results for Boop:

| Proxy | Frames | Frame p50 / p99 / max (ms) | Hitches | Depth |
|---|---|---|---|---|
| T0 drop 0.8 m | 181 | 6.34 / 10.39 / 12.5 | 0 | 6.32 mm |
| T2 squash 40% | 166 | 6.08 / 8.02 / 10.64 | 0 | 5.78 mm |
| T3 throw 12.46 m/s (`v_max` 14.66) | 121 | 10.92 / 18.33 / 205.71 | 6 | 11.07 mm |

Things step 2 must know from this:

- **Depth is over 5 mm at the released contact stiffness (1000)** on every
  proxy with the placeholder. The search must raise the body contact
  stiffness (it is one of the search settings).
- **T3 has one 206 ms frame and 6 hitches** at the first wall hit. Not yet
  explained: it is a candidate for the first of the three spikes of section
  12 (buffer growth or graph recapture). `metrics.worst_frames` in a sweep
  result names the frames.
- A coarse mesh goes deeper: vertex-only contact, long edges.

## 8. Prepared for step 2 (the sweep itself was not run)

- `physics/meshes.py`: `load_boop()` reads `assets/boop/boop.npz` (`verts`
  float32 N x 3, `tets` int32 M x 4) and `boop.json` beside it. It checks
  finite values, index range, positive volume (it flips a negative tet and
  says so), a closed manifold boundary and unused vertices. The solver's
  sign convention is the interchange convention: `det([b-a, c-a, d-a]) > 0`.
  Tested on files written by the test (no Boop asset exists yet).
- `physics/scenes.py`: passive proxies with released energies only.
  T0: drop 0.8 m. T1 proxy: drop 1.0 m. T2 proxy: a plate comes down by a
  smooth step to 60% of the body height, holds 0.5 s, lifts. T3 proxy: a
  launch at `0.85 * v_max` inside six separate wall boxes (the room is
  2.4 x 1.5 x 1.6 m). `placeholder_buddy()` is an egg, 0.3 x 0.4 m, for use
  until Boop exists. `collider_depth` measures the first half of `depth`.
- `physics/bench.py` and `scripts/bench_sweep.py`: the resumable sweep
  runner. One JSON result per configuration, atomic writes, a finished
  configuration is never run again, a `.started` marker counts runs that
  died, and after three deaths the configuration is recorded as `crashed`.
  `--supervise` runs chunks in child processes and restarts them. Each
  result has: finite, `v_max`, `sim_p99`, p50, max, hitches, worst frames,
  `I_self` (every frame), `depth`, inverted tets, volume ratio, max speed,
  step scale, `K_ref`, the one-frame error, trajectory statistics, T2
  recovery time, T3 contact episodes, the gates and `valid`.
  `--summary` groups by setting: valid only when T1, T2 and T3 are all valid;
  lowest worst-case `sim_p99` first.
- Grids: `smoke` (2 tiny configurations, for the runner's own tests) and a
  draft `coarse-gummy` (3 tests x 3 `dt` x 4 `r_q` x 4 K = 144, mesh `boop`).
  Step 2 owns the final axes. A grid can also be a JSON file.

Notes for step 2:

- T3 launches at `0.85 * v_max` of the candidate. With `r_q` = 20 mm and
  K = 20 that is 61 m/s in a 2.4 m room. The spec asks for it; a `speed`
  scene option exists if the orchestrator decides on a cap.
- `sim_p99` in a result is over all frames after a 2-frame warm-up that is
  then rewound (kernel load and graph capture are outside; a recapture or a
  buffer growth during the run is inside, as it should be).
- T2's "weight of 10 buddy masses" needs props (M1/M3). The proxy prescribes
  the plate motion, as section 13 says.
- T3 "three wall bounces" is counted as contact episodes over all six room
  surfaces (`metrics.surface_contacts` has them per surface).
- Timings are not valid when another program loads the GPU. One test run
  here started with 9.4 GB in use and 85% load from a Windows program and
  took four times as long. Each result stores `gpu_before`: check it.

## Machine restarts during this task (important)

The PC restarted three times without a clean shutdown while this task ran.
The Windows System log has Kernel-Power event 41 each time, bugcheck code 0
(no blue screen: a power loss, a reset, or a hard hang).

| Local time | Evidence | What was running here |
|---|---|---|
| about 10:30 | Event 1074 (power off started by the power button), then event 41 with a power-button timestamp | `uv pip install` of the torch stack (download phase), the example-data download |
| about 10:37 | Event 41 with a power-button timestamp, minutes after the boot | nothing of mine |
| about 11:21 | Event 41, no power button. The heartbeat job stopped at t=200 s | `uv pip install` (copy phase, about 5 GB into the WSL disk), the heartbeat job |

Both of my interrupted runs were in `uv pip install`. The cause is not
proven. `nvidia-smi` at 11:18 showed 4831 MiB in use and 100% utilisation from
another process on the desktop. Precautions taken: uv now hard-links from its
cache (no 5 GB copy) and runs with low concurrency. Every job is resumable.
The orchestrator must know about this: a detached job cannot survive a reboot,
it can only resume.

## Attempts

### Ten-minute detached job (gate: the job outlives the shell call)

- Attempt 1 (11:18 local). Hypothesis: a hidden `powershell.exe` holder,
  started with `Start-Process`, that runs `wsl.exe` in the foreground survives
  the shell call. Result: the shell call returned at once and the job ran on
  for 200 s, then the PC restarted (see above). Not a wrapper failure, but
  not a ten-minute proof either. Run again.
- Attempt 2 (20:13:56 UTC). Same wrapper, no change. Result: **pass**, 608 s,
  exit code 0.

### My own test expectations (not gates)

- `test_ball[1-55-160]`: my volume bound for the 55-vertex ball was too
  tight (a coarse polyhedron). Bound set to 0.85 of the sphere volume.
- `test_stage_breakdown_uses_cuda_events`: the first CUDA call carried
  start-up cost. The test now warms up first.
- `test_reference_rollout`: I asserted less than 10 mm floor penetration for
  the 309-vertex egg. Measured: 13.3 mm at K = 60. The test now records the
  fact (bound 20 mm). The 5 mm `depth` gate is untouched: it belongs to the
  step 2 search on the real mesh.
- `test_collider_depth`: depth inside a box is the distance to the nearest
  face, so at most half the plate thickness. Expectation corrected.

## Long jobs and how to restart them

No long job is running. The sweep was **not** run (step 2 owns it).

| Job | Start or resume (same command) | State on disk |
|---|---|---|
| Environment | `bash scripts/setup_env.sh full` in WSL. `locked` replays `requirements/lock-full.txt`. | `~/squishy-studio-env`, uv cache |
| Golden rollout | `python scripts/golden_rollout.py --source all --repeat 3` (`--write` stores new metrics) | `~/squishy-studio-cache/golden/` |
| Sweep | `python scripts/bench_sweep.py --grid <name or file> --supervise`, best through `scripts/run_detached.ps1` | one `<key>.json` per configuration in `runs/sweeps/<name>/`, references in `~/squishy-studio-cache/sweeps/reference/` |
| Detached job | `scripts/run_detached.ps1 -Name <n> -Command "<cmd>"`, `-Status` to look | `runs/jobs/<n>/` |

Every command in WSL starts with `source scripts/env.sh` from the project root.

---

# Step 2: measurements and the settings search on Boop

Read this part on resume. It is kept current while the work runs.

## State (update at each step)

- 2026-12-06, start of step 2. Another program uses the GPU and the CPU: a
  game started on the desktop at 13:08 local time (5.5 to 10.9 GB of GPU
  memory, 39 to 84% GPU load, about ten CPU cores). Every frame time taken
  while it runs is marked `timing_clean: false` and is measured again later
  (hard rule 8). The physics gates (depth, `I_self`, one-frame error,
  statistics) do not depend on the load, so that work goes on.
- The tools review arrived before any grid ran. Its fixes are in (see
  "Review" below). No result of step 2 was made with the old tools.
- New files: `physics/benchenv.py` (the `runs/BENCH_ACTIVE` flag, GPU and host
  CPU readings, clean or not), `physics/probe.py` (counts graph captures,
  contact-grid rebuilds and overflow fall-backs per frame, without a change to
  the vendored solver), `physics/grids.py` (the grids of the search).
- Scratch helpers of this session are in `.local/fable/` (not tracked).

## How to run things

All through the detached wrapper, from Windows PowerShell in the project root:

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 -Name <job> -Command "python scripts/bench_sweep.py --grid <grid> --supervise"
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 -Name <job> -Status
```

The same command resumes a sweep: finished configurations are skipped.
Results: `runs/sweeps/<grid>/<key>.json`. References: `~/squishy-studio-cache/sweeps/reference/`.
Grids are named in `physics/grids.py`.

## Review of the tools: the one fix pass (2026-12-06)

Source: `.local/reviews/m0-tools-opus-1.md` (4 must-fix, 9 should-fix) and the
orchestrator's rulings in `.local/reviews/m0-tools-orchestrator-rulings.md`.
It arrived before any grid ran, so no step 2 result uses the old tools.
Results carry `tool_version: "m0-2"`; references carry version `r2` in their key.

| Item | Decision | What changed | Test |
|---|---|---|---|
| M1 depth and `I_self` at frame ends only | fixed | `bench.gate_pass`: an untimed pass, one substep at a time, with `depth`, `I_self` and inverted tets checked after every substep. The gates read this pass. The value a frame-end check would give is kept beside it (`depth_frame_end`, `i_self_frame_end`). | `test_gates_are_checked_after_every_substep`, `test_substep_hook_sees_every_substep` |
| M2 `K_ref` on 16 states, not gated | fixed | (a) the search states always hold the impact frames (`reference.impact_frames`: the 4 frames with the largest velocity change, and the frame of deepest penetration with the one before it). (b) `bench.get_reference` verifies `K_ref` at `2 * K_ref` on every sampled state and doubles until it holds. (c) gate `k_ref` = converged and verified. (d) `find_k_ref` makes no run above `k_max`. | `test_k_ref_is_verified_on_every_state_with_the_impact`, `test_a_reference_that_is_not_verified_fails_the_gate`, `test_impact_frames_are_found`, `test_k_ref_search_reports_no_convergence` |
| M3 `sim_p99` from 2 or 3 frames with one-off events | fixed as ruled | `bench.timed_pass`: buffers reserved at 2 x the peak of the gate pass; the scene repeats until 600 frames are timed; only the first frame after each `set_state` is left out and it is reported (`first_frame_ms`); captures, grid rebuilds and overflow fall-backs inside timed frames are counted (`timed_events`). `sim_p99` is per test and `summarise` takes the worst of T1, T2, T3. Nothing is pooled. | `test_timing_reserves_buffers_and_times_600_frames`, `test_reserves_are_twice_the_peak`, `test_summary_takes_the_worst_test_and_never_pools` |
| M4 chance in T1 and T2, wrong minimum | fixed | First squash = first local minimum after contact. T1 and T2 proxies start lying on the back (`scenes.LYING`). T0 stays upright. | `test_first_bounce_is_measured_from_the_first_squash`, `test_t1_and_t2_proxies_lie_on_the_back_and_t0_stands` |
| S1 warm frame looks ahead | fixed | The history comes from one frame run from the reference state BEFORE the sampled one. Frame 0 starts cold. | `test_warm_start_comes_from_the_frame_before` |
| S2 extra gates in `valid` | fixed as ruled | `valid` = finite, `step_scale`, `v_max`, (`launch_speed`, `speed_held` on T3), `i_self`, `depth`, `k_ref`, `one_frame`, `statistics` (T1), `sim_p99`. Recovery, bounce count, inverted tets and volume are in `test_checks`. | `test_run_config_measures_everything` |
| S3 no step-size divergence gate | fixed as ruled | `reference.step_scale_divergence`: the last 0.5 s above 2 x the median of the run, or 30 rising frames in a row, or not finite. Gate `step_scale`. The same rule is recorded for the reference rollout (`reference_step_scale`), so a misfire of the rule can be seen. | `test_step_scale_divergence_rule` |
| S4 statistics pass when both sides miss | fixed | A value missing on either side fails. The reference must have settled. | `test_compare_statistics_is_strict_by_default` |
| S5 `summarise` can mix results | fixed as ruled | The setting key holds the number of states. Two results for one (setting, test) in a folder raise an error. A result made with other limits does not count. T3: gate `launch_speed` >= 0.85 x target. | `test_summary_refuses_mixed_results_old_limits_and_few_states` |
| S6 200 states only by chance | fixed | `sample_states` returns exactly the count asked for (it tops up), plus the impact frames. The summary needs 200 states over T1 to T3. | `test_sample_states_gives_the_count_asked_for_and_the_frame_before` |
| S7 T2 squash the same on every preset | fixed by a measurement | `scenes.plate_reaction` reads the force on the plate from the released penalty law. `scripts/m0_measure.py squash` finds, per preset, the squash at which the plate carries 10 buddy masses. | `test_plate_reaction_follows_the_penalty_law` |
| S8 cost of the live `I_self` check | measurement | `scripts/m0_measure.py iself`. Not part of the M0 gate. | - |
| S9 grid without stiffness and damping | fixed | The grids of `physics/grids.py` have both contact stiffnesses and the damping rate as axes. | `test_grids` |
| Note: "T3 confirms `v_max`" has no check | fixed | Gate `speed_held` on T3: the mean position moves over the first frame at 0.97 x the launch speed or more. | `test_launch_speed_held` |
| Note: reference cache key has no version | fixed | `REFERENCE_VERSION` is part of the key. | `test_k_ref_is_verified...` |
| Note: T3 bounce count includes floor hops | fixed | It is a reported check now, and `wall_bounces` is recorded beside it. | - |
| Note: fixtures for degenerate triangle pairs | fixed | See "Degenerate pairs" below. | `test_degenerate_pairs` |
| Note: "kernel 35, brute force 35" in step 1 | wording corrected | That run checked brute force only on the faces the kernel flagged: it proves the 35 are real, not that none was missed. The independent check on a full mesh is `test_overlapping_solids`. A full brute force on the released ball (140,828 faces, 1e10 pairs) is not practical. | - |
| Note: `depth` part 2 (prop points inside the buddy) | not in M0 | The M0 proxies have flat walls and a plate wider than the body: the deepest point of a triangle is at a vertex there. Part 2 comes with props (M1, M3). | - |
| Note: the reference keeps the candidate's `r_q`; statistics on T1 only | recorded | No change. Both are named in `docs/M0_BENCHMARKS.md`. | - |

One measured effect of S1: on the 309-vertex test egg the old warm start made
K = 2 look worse than it is (4.7 mm, against 2.1 mm cold). With the history of
the frame before, K = 2 is under 3 mm there. The old test asserted that K = 2
fails. It now asserts the order of the errors, and that one state more than
3 mm off fails the gate.

## Step 2 findings (2026-12-06)

### Grid `look` (Gummy, dt 1/300 s, K = 15, no reference, no timing)

| Test | Result |
|---|---|
| T0, upright, 0.8 m | Boop falls flat: bounding height 0.400 m to 0.151 m. Peak `I_self` 36 to 45, 5 to 10 inverted tets, in the fall-over. Depth 3.75 mm at body-contact stiffness 1e3, 0.04 mm at 1e4. |
| T1, lying, 1 m | Depth 3.1 to 3.2 mm at 1e3, 0.00 mm at 1e4. `I_self` 0, no inverted tet. |
| T2, lying, 40% squash | Depth 2.0 mm at 1e3, 0 mm at 1e4. `I_self` 0. |
| T3, 8.5 m/s | Fails: `I_self` 6 to 59, depth to 13.3 mm (4.1 mm at frame ends: the per-substep gate of review M1 matters). |

Buffers: rows at most 18 / 30 (r_q 5 mm) and 62 / 90 (r_q 20 mm); pairs at
most 1,175 / 3,671 and 17,745 / 44,956 (vertex-triangle / edge-edge). With
default buffers a run has up to 7 graph captures, 9 grid rebuilds and 4
overflow fall-backs.

### Grid `feasible` (T3 at 8.5 m/s on every preset, K = 15 to 120, r_q 5 and 20 mm, body-contact stiffness 1e4)

| Preset | Result |
|---|---|
| Jelly | Every setting fails `I_self` (11 to 141 pairs at K <= 60). All crossing pairs at K <= 30 are neighbours on the surface (a fold), none is a far pair. |
| Gummy | The same: 7 to 61 pairs at K <= 30, all near. |
| Rubber | K = 30 at r_q 20 mm passes every T3 gate. K = 60 passes `I_self` and depth. |
| Dough | K = 60 and 120 at r_q 5 mm and K = 30 and 60 at r_q 20 mm pass. K = 15 and 30 at r_q 5 mm do not hold the launch speed (6.4 and 7.7 m/s in the first frame). |
| K = 120 | Blows up on Jelly, Gummy and Rubber (thousands of crossing pairs, 250 mm depth). More iterations made it worse. |

Two causes found with step-scale traces (`.local/fable/trace_t3.py`):

1. **The step scale has a dead floor.** See `third_party/nedo/PATCHES.md`,
   "Step-scale floor". With K = 120 the scale falls to the upstream floor
   (2e-9 m) in flight. That is below float32 resolution, so no update moves a
   vertex and the optimizer stays there. After the wall the body flew 16
   frames with no elastic force and crossed itself. With a floor of 1e-6 m the
   same run is clean. Patch: the floor is a run-time value (default upstream),
   `SimSettings.step_scale_floor` = 1e-6 m, the golden scene keeps upstream.
   Test: `test_step_scale_floor_keeps_the_optimizer_alive`.
2. **The step-size rule of the review misfires.** "Largest value of the last
   0.5 s above 2 x the median of the run" failed Rubber K = 60 (no crossing,
   no inverted tet, depth 0.5 mm, at rest at the end) because the scale after
   a frame jumps between 1e-7 and 1e-5 m at rest. The same rule passed the
   Rubber K = 120 run that had blown up. The rule is now "the median of the
   last 0.5 s above 2 x the median of the run, or 30 rising frames, or above
   1 m, or not finite". The answer of the review's rule is still in each
   result (`step_scale.last_max_rule`), and each result keeps the trace
   (`step_scale_trace`). The orchestrator ruled "use the reviewer's rule": this
   is a change to that ruling, made on the evidence above. It is in the final
   report as a decision to confirm. Test: `test_step_scale_divergence_rule`.

`TOOL_VERSION` is `m0-3`, and the rule is part of the limits of a result, so
no older result can count in a summary.

## Attempts of step 2

### Gate: T3 at 8.5 m/s with `I_self` = 0 on the soft presets (Jelly, Gummy)

- **Attempt 1.** Hypothesis: the folds are an iteration shortage, and K = 60
  to 120 removes them once the optimizer no longer dies at the floor. Change:
  the step-scale floor (above). Re-run: grid `feasible2` (T3, all presets,
  K = 30, 60, 120, r_q 5 and 20 mm). Job `floor`.
  **Result: not enough.** The floor works: K = 120 no longer blows up on any
  preset. Rubber passes T3 at K = 60 and 120 (r_q 5 mm) and at K = 30, 60, 120
  (r_q 20 mm). Dough passes at K = 120 (r_q 5 mm) and K = 30, 60, 120 (r_q
  20 mm). Jelly and Gummy keep 8 to 23 crossing pairs at every K, and the
  count is the same at K = 60 and K = 120 (Jelly 11, Gummy 12): the folds are
  in the converged solution, not an iteration shortage. All pairs are near
  pairs. `.local/fable/trace_t3.py ... where=1` shows where: the creases
  between arm and torso and between head and torso (rest height 0.15 to
  0.26 m). The wall hit closes a crease, and the faces across it cross. The
  solver's two-ring contact filter never tests such a pair.
- **Attempt 2.** Hypothesis: with a one-ring filter the solver tests the
  faces across a crease, and DAT keeps them apart. Change: `filter_rings` = 1.
  Re-run: grid `rings1` (Jelly and Gummy, T3, K = 30 and 60, r_q 5 and 20 mm).
  Job `a2`.
  **Result: passes.** All 8 runs pass every T3 gate: `I_self` 0 on each
  substep, depth at most 0.05 mm, launch speed held. Jelly keeps at most 2
  inverted tets for 4 substeps (reported only). The gate needed 2 of its 4
  attempts. `filter_rings` = 1 is now part of every grid (`grids.FOUND`),
  with a body-contact stiffness of 1e4.

### Other measurements of this stage (job `a2`)

- Golden rollouts with the patched solver: `tests/physics/test_golden.py`,
  8 passed. `scripts/verify_vendor.py`: 54 upstream files, 2 patched, clean.
- T2 squash that loads the plate with 10 buddy masses (565 N), dt 1/300 s,
  K = 60, `runs/m0/squash.json`: Jelly 0.59, Gummy 0.43, Rubber 0.30, Dough
  0.23 of the lying body's height. These are in `grids.T2_SQUASH`.
- Upright against lying, Gummy, 1 m drop, K = 60 against K = 120
  (`runs/m0/chaos.json`): both poses agree within 20%. Lying agrees to 5
  digits (first bounce 0.15319 m against 0.15319 m). Upright differs by 3.6%
  (0.1573 m against 0.1518 m), because Boop falls over. The wobble ends after
  0.42 s (lying), so 3 s of T1 are enough for the reference to settle.
- Degenerate triangle pairs, kernel against brute force
  (`test_degenerate_pairs`, 11 cases): they agree on touching, 1 um above
  and below, an edge in a face, a 1:100 size ratio and a 1:500 sliver. They
  differ on two overlapping triangles in one plane: the kernel counts the
  pair, the brute force does not. The kernel's answer is the safe one.

### Gate: `sim_p99` at most 10 ms (worst of T1 to T3)

Grid `probe_time` (Gummy, frame time only, 16 runs, every run with the game on
the GPU at 35 to 99%: polluted, for the shape only):

- Frame time goes with the iterations a frame, whatever the time step:
  75 iterations a frame cost 14 to 15 ms under load at 1/300 s (K = 15) and at
  1/180 s (K = 25). 150 iterations a frame cost 25 ms.
- T3 costs far more than T1 at the same setting, and its flight frames are
  the slowest (45 to 54 ms under load at r_q 5 mm, against 24 ms at rest).

Stage profile (`.local/fable/prof.py`, Gummy, dt 1/120 s, K = 38, r_q 20 mm,
GPU at 37% from the game):

| Window | Graph frame, median | Detections a substep |
|---|---|---|
| T1 at rest | 6.9 ms | 0.02 |
| T3 at rest | 7.4 ms | 0.02 |
| T3 flight at 8.5 m/s | 15.0 ms | 10.3 |

Cause: DAT lets a vertex move `gamma * r_q / 2` in one projection, and each
projection that reaches the bound detects the contacts again (in the graph).
A body that crosses the room pays about 20 detections a frame for its rigid
motion alone, at any time step (142 mm a frame / 8.5 mm).

- **Attempt 1.** Hypothesis: the detections of a flight are for the rigid
  motion, and a frame that moves with the body removes them. Change:
  `SimSettings.comoving` (default on) in `physics/sim.py`: the solver gets the
  body in a frame that moves with the body's mean velocity, the room moves
  the other way, and `Sim.positions` and `Sim.velocity` give world values. No
  change to the vendored solver: it refits moving colliders in its captured
  graph already, and it gives their motion to the friction. The frame slows
  down with the damping (derivation in the comment above `Sim.step`). The
  golden scene keeps it off. Re-run: the same profile.
  **Result:** T3 flight 15.0 ms to 7.3 ms (0.12 detections a substep). The
  wall and floor hits (0.2 to 0.45 s): median 9.2 ms, largest 10.9 ms. T1 at
  rest 6.3 ms. (GPU at 22% from the game: still not a clean number.)
  Tests: `test_comoving_frame_does_not_change_the_motion` (a throw, a wall
  hit and a bounce agree with the world frame: 0.2 mm in flight, with and
  without damping) and `test_comoving_frame_snapshot_round_trip_in_flight`.
  A second gain: the collider query of a substep now runs at the position
  that the body will have, so a fast body is no longer culled from a wall
  that it reaches within the substep.

Every grid from `coarse` on runs with the co-moving frame. `look`,
`feasible`, `feasible2` and `rings1` ran in the world frame.

### Grid `coarse` (stopped after 6 of 144) and grid `pilot`

- `coarse` (physics gates only) was stopped: its first 6 runs show that the
  cheapest settings (dt 1/300 s, K = 15, r_q 5 and 10 mm) pass depth,
  `I_self` and the launch speed on T1, T2 and T3 with the co-moving frame and
  the one-ring filter. The physics gates no longer set the lower end of K.
- `pilot` (Gummy, dt 1/300 s, K = 15, r_q 5 mm, measured in full): `K_ref` =
  60 on T1, T2 and T3, verified at K = 120 on 70 to 72 states of each test
  (largest change 0.0055 mm on T1). One-frame error, largest over the
  states: T1 0.33 mm, T2 0.05 mm, T3 2.25 mm (limit 3 mm). T1 statistics
  within 1% of the reference. Depth 0.00, 0.00 and 0.33 mm. `I_self` 0.
  Frame time with the game at 64 to 99% GPU (polluted): p50 15.4, 19.5 and
  28.6 ms. The order T1 < T2 < T3 follows the number of collider parts (1, 2
  and 6): each substep refits and queries every part.
- A full measurement costs 73 to 86 s a run. The frame time is useless while
  the game runs. New mode `gates` (`physics/bench.py`): every gate but the
  frame time. A summary counts a setting as valid only with a reference
  result and a frame time for each test
  (`test_summary_needs_a_reference_and_a_frame_time`). The frame time of the
  settings that pass comes from a `timing` run on a quiet GPU.

### Grid `search` (the coarse grid of section 11, Gummy, mode `gates`)

dt 1/300, 1/180, 1/120 s; r_q 5, 10, 15, 20 mm; about 25, 45 and 75
iterations a frame (K = 5, 9, 15 / 8, 15, 25 / 12, 22, 38); one-ring filter,
body-contact stiffness 1e4, co-moving frame. 31 settings have a formula
`v_max` of 10 m/s or more (5 are dropped), 93 runs. Job `search`. Restart
with the same command (finished runs are skipped):

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 -Name search -Command "python scripts/bench_sweep.py --grid search --supervise"
```

**Result of `search` (93 runs, Gummy, every gate but the frame time):**

| dt | K (iterations a frame) | r_q 5 mm | 10 mm | 15 mm | 20 mm |
|---|---|---|---|---|---|
| 1/300 s | 5 (25) | not run (`v_max`) | T1, T3 fail (depth to 19 mm, one-frame 7.5 mm) | fail | fail |
| 1/300 s | 9 (45) | T3 fails (depth 7.2 mm, one-frame 4.8 mm) | T3 depth 5.10 mm: fails | T3 depth 5.46 mm: fails | **passes** (T3 depth 4.78 mm, one-frame 2.24 mm) |
| 1/300 s | 15 (75) | **passes** | **passes** | **passes** | **passes** |
| 1/180 s | 8, 15, 25 | every setting fails: T1 statistics (first bounce 41% below the reference at K = 25) and T3 one-frame error (3.7 to 13 mm) |
| 1/120 s | 12, 22, 38 | every setting fails: T1 one-frame error (5.4 mm at K = 38) and statistics (first bounce 64% low), T3 one-frame error (7 to 26 mm) |

- `K_ref` = 60 on every test and radius (verified at K = 120).
- **Only dt = 1/300 s is valid.** The larger steps fail the convergence gate
  at every K: the loss is the damping of the time step, not an iteration
  shortage. Section 17 item "dt = 1/120 s with DAT and contact" is settled:
  it runs clean, but it is not accurate enough.
- At dt 1/300 s the edge is between K = 9 and K = 15, and the gate that binds
  is the T3 depth. Next: `refine` (K = 10 to 13 at r_q 10, 15, 20 mm) and
  `contact` (body-contact stiffness 3e3 and 3e4, self-contact stiffness 1e4,
  damping 1 /s, at r_q 20 mm, K = 9 and 12). Job `refine` runs both.

### Grids `refine`, `contact` and `presets` (queued 2026-12-06 23:08 UTC)

Jobs: `refine` runs `refine` then `contact`. Job `presets` waits for both and
runs `presets` (Jelly, Rubber and Dough at dt 1/300 s: K = 10, 12, 15 at r_q
10, 15, 20 mm and K = 9 at r_q 20 mm, mode `gates`). After a restart of the
PC, start them again one after the other (finished runs are skipped):

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 -Name refine -Command "python scripts/bench_sweep.py --grid refine --supervise; python scripts/bench_sweep.py --grid contact --supervise; python scripts/bench_sweep.py --grid presets --supervise"
```

`refine` so far (Gummy): K = 10, 11 and 12 pass at r_q 10, 15 and 20 mm
(T3 one-frame error 1.6, 1.3 and 1.0 mm, depth at most 2.6 mm, `I_self` 0).
The edge at dt 1/300 s is K = 9 to 10: 50 iterations a frame.

**Result of `refine` (36 runs, Gummy, every gate but the frame time):** all 12
settings pass (K = 10, 11, 12, 13 at r_q 10, 15, 20 mm). T3 one-frame error
1.6 mm (K = 10) to 0.7 mm (K = 13), depth at most 2.6 mm, `I_self` 0, no
inverted tet, `K_ref` 60. With `search`: at dt 1/300 s K = 9 passes at r_q
20 mm only, K = 10 and more pass at 10, 15 and 20 mm.

Prepared while the GPU was busy (no GPU use): grids `times` (frame time of the
settings that can be valid, every preset, mode `timing`) and `burst` (T2 over
K = 15 to 50, every preset), `scripts/m0_report.py` (the tables of
`docs/M0_BENCHMARKS.md` from the result files), and sections 1 to 4 of
`docs/M0_BENCHMARKS.md`.

Order of the GPU work that is left (one job at a time): `contact`,
`presets`, then `times` and `burst`, then T0 and the literal throw at the
chosen setting, then `scripts/m0_measure.py recapture`, `profile`, `spikes`,
`iself`, then the tests.

### GPU hold by the orchestrator (2026-12-06 23:37 UTC): PAUSED

The orchestrator stopped the `presets` sweep at 65 of 90 runs (SIGTERM; a game
runs on the GPU and the user asked for less GPU use) and put a hold on all GPU
work. I had started `times` a moment before the order reached me. I stopped it
at once (4 runs done). Those 4 results are in `runs/sweeps/times_hold/` and do
not count. `runs/sweeps/times/` is empty again. The `.started` markers of the
stopped runs are removed. `runs/BENCH_ACTIVE` is removed. No GPU process of
mine is left. **Start no GPU work until the orchestrator sends the resume
order to this thread.**

Note for the orchestrator's rule 2: `refine`, `contact` and `presets` ran in
mode `gates`. They hold no frame time at all, so nothing in them can pass or
fail the `sim_p99` gate. Their physics results do not depend on the load.

**Result of `contact` (24 runs, Gummy, r_q 20 mm):** body-contact stiffness
3e3 fails at K = 9 (T3 depth 5.65 mm), 3e4 passes and holds the depth at
0.0 to 0.4 mm, self-contact stiffness 1e4 gives no gain, damping 1 /s lowers
the T3 one-frame error by a quarter (0.68 against 0.91 mm at K = 12) and
fails T1 depth at K = 9 (5.45 mm). 1e4 / 1e3 / no damping stay for Gummy.

**Result of `presets` (65 of 90 runs):** Jelly passes from K = 10 at r_q 10,
15, 20 mm (K = 9 at 20 mm fails T1 depth, 5.10 mm). Rubber fails the T3
one-frame error at every K up to 15 (7.1, 5.3, 3.4 mm at K = 10, 12, 15; the
worst state is the wall hit, frame 14). Dough at K = 10 fails T1 (5.5 mm) and
T3 (13.1 mm). `K_ref` 60, but 120 for Dough T3 at r_q 10 mm.

**Frame time, from the 4 runs of `times_hold` (Gummy, K = 10; shape only):**
T1 p50 5.3 ms, p99 6.8 to 8.3 ms. T2 p99 8.0 ms. T3 at r_q 10 mm: p50 7.0 ms,
p99 14.3 ms. The 12 frames of the first wall hit take 14.0 to 15.3 ms, the
rest 5.7 to 6.0 ms, the flight 6.4 to 6.6 ms. No capture, rebuild or overflow
in a timed frame: not a preallocation problem.

**Gate `sim_p99`, attempt 2 (prepared in code, NOT run, NOT tested on the
GPU).** Hypothesis: in a wall hit a part of the body has stopped and the
co-moving frame still moves with the mean velocity, so stopped vertices move
at up to 8.5 m/s in the frame and cross the DAT bound again and again (6.7 x
the refresh speed at r_q 10 mm, 3.3 x at 20 mm). Change:
`SimSettings.frame_velocity = "midrange"` (default `"mean"`, so nothing
changes until it is chosen): the frame follows the middle of the range of
the vertex velocities. It is not part of a reference key (`bench.NOT_PHYSICS`).
Re-run: grid `frame`. Test: `test_comoving_frame_does_not_change_the_motion`
now has both values (GPU test, owed).

Done on the CPU during the hold (GPU hidden with `CUDA_VISIBLE_DEVICES=`):

- Grids `times` (new order), `stiff`, `frame`, `burst`, `t0`, `literal`
  (`grids.CHOSEN_K`, `grids.CHOSEN_RADIUS`: provisional, Jelly and Gummy at
  K = 10, r_q 20 mm). `scripts/m0_report.py` writes the tables of the
  document between markers (`--into`, `--marker`).
- `docs/M0_BENCHMARKS.md`: sections 1 to 14, with a status block at the top.
- `python -m pytest tests/physics -m "not gpu" -q` with the GPU hidden:
  68 passed, 60 deselected.

**Owed on the GPU, in this order** (the commands are in section 12 of
`docs/M0_BENCHMARKS.md`): the tests (128), `frame` (4 runs, quiet GPU),
`times` (108 runs, quiet GPU), `stiff` (42 runs), the choice of r_q and
`K_base`, `burst` (56 runs, quiet GPU), `t0` and `literal`, then
`scripts/m0_measure.py recapture`, `profile`, `spikes`, `iself`. After that:
fill the tables (`scripts/m0_report.py ... --into`), the final report, and
`python scripts/prepush_scan.py --all`.

Attempts used: gate "T3 `I_self` on the soft presets" 2 of 4 (passed). Gate
`sim_p99` 1 of 4 (attempt 2 prepared). No fallback taken.

## Review of step 2 (2026-12-06): fixes made on the CPU during the GPU hold

Source: `.local/reviews/m0-step2-opus-1.md` (2 must fix, 8 should fix, 5
frame-time remedies) and the orchestrator's rulings in this thread. **The GPU
hold is still in force. Nothing below has run on the GPU.** Tool version
`m0-4`, reference version `r3`.

| Item | Ruling | What changed | Test |
|---|---|---|---|
| M1 the pass with a check after every substep chose the frame 5 times a frame, play once | accepted, binding | New module `physics/frame.py` (`MovingFrame`: host arithmetic only). The frame velocity is chosen only at substep indices that are a multiple of the substeps of a rendered frame (`schedule`), inside `Sim.step`, whatever the count of a call. Way (a) of the ruling, made a property of `Sim.step` and not a flag that a caller could forget. | `tests/physics/test_frame.py` (5 tests, no GPU): 7 ways to cut 40 substeps into calls give the same frame velocity and offset after each substep. `test_substep_calls_and_frame_calls_choose_the_same_frame` (GPU, owed). |
| M2 T3 one-frame error never sampled the middle of the wall hit | accepted | `reference.first_contact_frames`: from the frame before the first contact with a collider part that the body did not touch at the start, to 10 frames after it. Always part of the sampled states and of the `K_ref` search states. T3 wall hit, T1 floor impact, T2 plate touch-down. `scenes.collider_gaps`. Each result holds `reference_first_contact` and `reference_sampled`. | `test_first_contact_frames_hold_the_whole_episode` (no GPU), `test_k_ref_is_verified_on_every_state_with_the_impact` (GPU, owed). |
| S1 "the equations do not change" is true for the M0 room only | accepted | Comment in `physics/sim.py`, module text of `physics/frame.py`, section 4.4. Guard: `MovingFrame.speed_cap` = (cull radius - contact radius) / dt, 14.4 m/s at dt 1/300 s. The 5 cm after-contact tolerance is removed. | `test_the_cap_keeps_a_touching_vertex_inside_the_cull_radius` (no GPU). `test_comoving_frame_agrees_at_a_wall_hit` (GPU, owed: one frame at K 120 from each state of a wall hit, frame on against off, under 0.3 mm). |
| S2 `speed_held` no longer shows that DAT allows 8.5 m/s | accepted | Grids `world` (T3 with `comoving=False` at each chosen setting) and `spin` (T3 with 38.9 rad/s about z: 8.5 m/s at the farthest vertex). The frame rule is part of the key of a reference again, so `K_ref` is verified with the rule of the candidate. | owed |
| S3 step-size rule | new rule confirmed, with two additions | Clause "largest value of the last 0.5 s above 10 x the run median", limit 0.1 m in place of 1 m. The evidence text now cites the counts of the review. | `test_step_scale_divergence_rule` (no GPU). |
| S4 the 1e-6 m floor binds in every T1 and T3 run | accepted | `third_party/nedo/PATCHES.md` and section 4.1 corrected. `scripts/m0_measure.py floor` (one frame at `K_ref`, floor against upstream, on every sampled state of T1 and T3; kinetic energy of the last 0.5 s of T1). | owed |
| S5 three statements | accepted | Section 3 (the K 60 to 120 change: up to 0.166 mm, table by preset), section 4.2, section 4.4. | - |
| S6 M1 handover | accepted | Section 13, "Handover to M1": reads, writes and inputs, the rollback in world velocity, the speeds, when the frame is chosen. | - |
| S7 robust midrange | my call: added | `frame_velocity="robust"` (middle of the 2nd and 98th percentile). It is one more value in grid `frame`. | GPU, owed |
| S8 non-determinism | accepted | Grid `confirm`, run three times (`--name confirm1` to `confirm3`). `scripts/m0_report.py --worst`. | owed |
| Remedy 3 (choose the frame on the GPU on every substep) | not taken now | It needs a vendor hook or a one-substep replay loop, and cannot be tested without the GPU. It stays a candidate after attempt 2. | - |

Grids after the review (`physics/grids.py`): `frame` (18 runs), `final` (78),
`times` (78), `confirm` (6, three times), `world` (2), `spin` (2), `burst`
(56, T2 and T3), `t0`, `literal`. `stiff` is gone: it is part of `final`.
`CHOSEN_RADIUS`, `CHOSEN_FRAME`, `CHOSEN_K`, `CHOSEN_DAMPING` in that file
hold the provisional choice. `scripts/m0_report.py` has `--gates` and
`--worst`. `scripts/m0_measure.py profile` has a third window, the first wall
hit of T3, and `--set` takes a bare word (`frame_velocity=midrange`).

CPU-only state: `python -m pytest tests/physics -m "not gpu" -q` with
`CUDA_VISIBLE_DEVICES=` (GPU hidden): **80 passed, 64 deselected**. `pyflakes`
on every changed file: clean. The 64 GPU tests are owed. Five are new and
have never run: three cases of `test_comoving_frame_agrees_at_a_wall_hit`,
`test_substep_calls_and_frame_calls_choose_the_same_frame`, and the
`"midrange"` cases of `test_comoving_frame_does_not_change_the_motion`. The
code of `Sim.step` changed and has not run on the GPU: a failure of the test
suite at the resume comes before every other run.

**The order of the owed GPU runs is section 12 of `docs/M0_BENCHMARKS.md`**
(13 steps, about 4 hours, 1.5 hours of them on a quiet GPU). Gate `sim_p99`:
1 of 4 attempts used. Attempt 2 is the `"midrange"` frame, measured by grid
`frame` with the stage profile of the wall hit. If it fails: stop and report
(ruling: a cross-model diagnostic review comes before attempt 3).

## Resume after the GPU hold (2026-12-07 UTC)

The orchestrator lifted the hold. New standing rule from the owner: yield the
GPU when another program loads it, for EVERY GPU job, to the end of the build.

- `scripts/gpu_quiet.py` (new): `python scripts/gpu_quiet.py --wait <s> &&`
  goes in front of the jobs that cannot wait by themselves (pytest,
  `scripts/m0_measure.py`). Exit 0 on three quiet readings in a row, 11 if
  the GPU did not become quiet. It makes no CUDA context.
- `scripts/bench_sweep.py --yield-gpu` (new): for sweeps with no frame time
  (gates mode). The process waits for a quiet GPU before each chunk and keeps
  every result. Timed sweeps keep `--require-clean`. Every sweep now runs
  with `--chunk 3 --wait-clean 900`.
- Step 1 of section 12, job `tests` (GPU 12 %, 2761 MiB, clean):
  **144 passed** in 158 s, and `verify_vendor.py`: 54 upstream files, 1 left
  out, 2 patched, clean. The five new GPU tests passed, with the wall-hit
  agreement of the frame (on against off, below 0.3 mm RMS at K 120) for
  `mean`, `midrange` and `robust`.

### Step 2 of section 12: grid `frame` and the wall-hit profile (attempt 2 of 4 on `sim_p99`)

Hypothesis of attempt 2: the `"midrange"` frame (middle of the bounding box)
keeps more vertices slow in the frame at a wall hit than the `"mean"` frame,
so fewer projections reach the DAT bound, so fewer contact detections run in
the impact frames. One change: `frame_velocity`. One re-run: grid `frame`
(18 timed runs, Gummy, K 10, tool m0-4, all on a quiet GPU: other programs 1
to 7 %, 2.7 GiB, host CPU 14 to 22 %) and two stage profiles.

`sim_p99` in ms (T1 / T3), Gummy, K 10, dt 1/300 s:

| r_q | mean | midrange | robust |
|---|---|---|---|
| 10 mm | 6.17 / 12.68 | 7.29 / 11.38 | 6.72 / 12.90 |
| 15 mm | 6.07 / 10.63 | 6.02 / 10.34 | 6.95 / 10.34 |
| 20 mm | 5.93 / **9.17** | 5.94 / 9.29 | 6.93 / 10.20 |

Wall-hit window of T3 (0.2 to 0.35 s, r_q 20 mm): 3.24 detections a substep
with `mean`, 3.09 with `midrange` (flight: 1.30 and 1.21, dense contact 0.04
and 0.04). Median graph frame in that window 9.37 ms (`mean`) and 12.30 ms
(`midrange`), 9 frames each, one run each.

Result: **the hypothesis is false at r_q 20 mm.** The frame rule changes the
number of detections at the wall by 5 %, and `sim_p99` by less than the
spread between runs (about 1 ms). At r_q 10 mm `midrange` gives 1.3 ms, and
that is not enough there. The detections at the wall come from the
deformation (the front of the body stops, the back still moves at 8.5 m/s:
no rigid frame makes both slow), not from the choice of the frame.
The radius is the axis that helps: r_q 10 -> 15 -> 20 mm gives 12.7 -> 10.6
-> 9.2 ms on T3. Decision: `CHOSEN_RADIUS = 0.020`, `CHOSEN_FRAME = "mean"`
(no gain from the other rules, and `K_ref` is verified with `mean`).

State of the gate after attempt 2: on single quiet runs Gummy at K 10, r_q
20 mm is inside 10 ms with 0.8 ms to spare (T3 9.17 ms, T1 5.93 ms). The
gate is decided by `times` and by the worst of the three `confirm` runs. If
fewer than two presets pass there, that is the failure of attempt 2: stop
and report before attempt 3 (ruling).

### Steps 5 and 6: grids `final` and `times` (2026-12-07 00:35 to 01:23 UTC)

78 gates runs (`--yield-gpu`) and 78 timed runs (`--require-clean`), tool
m0-4, references r3, r_q 20 mm, `"mean"`. The job waited several times for a
host CPU load under 50 % (other work on the machine). Every timing is from a
quiet moment. One run for each setting:

- Gummy: valid at K 9 (`sim_p99` 8.91 ms, T1 depth 4.75 mm of 5) and K 10
  (9.60 ms, depth 2.10 mm). K 11 and 12: 10.23 and 10.09 ms.
- Jelly: K 9 fails T1 depth (6.26 mm). K 10, 11, 12 pass every gate but the
  frame time: T3 10.07, 10.24, 10.09 ms.
- Rubber: valid at K 15 with damping 1 /s (T3 one-frame 2.64 mm, 9.80 ms).
  Without damping T3 one-frame passes from K 17 (2.47 mm), at 11.7 ms.
- Dough: no valid setting. T3 one-frame error 3.21 mm at K 25 with damping,
  and 10.7 ms already at K 18.
- Damping 1 /s lowers the T3 frame time of Rubber by 0.5 to 1.3 ms at the
  same K. Damping is a search axis of the brief, so I added damping 1 /s for
  Jelly and Gummy to `FINAL_DAMPING` (24 settings more in `final` and
  `times`, job `final2`). Not an attempt.

Grid `confirm` is now mode `full` (every gate and the frame time in one run)
over the candidates `CONFIRM` in `physics/grids.py`: Jelly K 10 with damping
0 and 1, Gummy K 9, K 10, and K 10 with damping 1, Rubber K 15 with damping
1. Three repetitions, quiet GPU, the worst run decides.
`scripts/m0_report.py --worst` shows the damping, the span of `sim_p99` and
one verdict for each setting. All six candidates and all their runs go in
the document, also the ones that fail.

### 2026-12-07 01:28 UTC onward: a game runs, the jobs wait

Job `final2` started at 01:27 UTC. It first waited for the host CPU (100 %),
then a game started (other programs: 36 to 57 % GPU load, 7.7 GiB). It has
run nothing in 2 hours and waits by itself (`--give-up-after 8`, to about
09:27 UTC). Job `confirm` is queued behind it in a second detached holder:
it sleeps until `final2` ends, then runs `confirm1` to `confirm3` with
`--require-clean`. My background waiter reached its 2 hour limit at 03:27
UTC and was stopped by the harness. No GPU work of this session runs while
the game runs.

`docs/M0_BENCHMARKS.md`: Status block, section 8 (frame time on the final
path, attempt 2, table `final`) and section 12 (commands with the yield
rule, what is done) are rewritten. Section 9 still holds search evidence: it
is rewritten after `confirm`.

### 2026-12-07 04:07 to 04:40 UTC: the game ended, `final2`, `confirm`, `ctimes`, `paced`

The game ended at about 04:05 UTC. `final2` (the 24 settings with damping
1 /s on Jelly and Gummy, gates and frame time) and the queued `confirm` ran.

**Damping 1 /s on Jelly and Gummy (one run each):** valid at Jelly K 9 to 12
(T3 `sim_p99` 8.18, 8.57, 8.97, 9.04 ms) and Gummy K 10 to 12 (8.40, 8.76,
8.86 ms). It lowers the T3 frame time by 0.8 to 1.5 ms at the same K. Gummy
K 9 with damping had 18.10 ms on T1 and 14.18 ms on T3 in that run: a slow
run as a whole, taken while the game closed, not a property of the setting.

**`confirm` (mode `full`, three times, tool m0-4), now `confirm1_m04` to
`confirm3_m04`:** every candidate passes every physics gate in every run
(one-frame error, depth, `I_self` 0, step scale, launch speed). **Every
candidate fails `sim_p99` in at least one run** (T3 9.0 to 15.8 ms, T2 6.9
to 12.2 ms). Two causes, both read from the per-frame times:

1. A start effect of the timed pass in mode `full`. The first 28 frames of
   the first of the six timed repetitions are 1.3 to 1.5 times slower than
   the same frames of the other five (median over the 54 runs: 1.47 x at
   frame 0, 1.44 x at frame 12, 1.16 x at frame 20, 1.02 x at frame 28, 1.00 x
   after). The wall hit of T3 is at frames 12 to 19, so it lands in that
   window: 11 to 18 ms in the first repetition, 8 to 10 ms in the other
   five. In mode `timing` (grids `times`, `frame`) the same ratio is 1.01 to
   1.03. In mode `full` the GPU has done little for a long time before the
   timed pass (the pass with the checks is host work), then rests 1.1 s for
   the load reading, and the timed pass had 2 warm-up frames, before the
   reading.
2. A burst from outside in one run (`confirm2_m04`, Gummy K 10, T3): frames
   233 to 328 of 714, about 1 s, up to 26 ms, 7 frames over 16.67 ms, at
   frame numbers that are calm in every other repetition. Host CPU 27 %: the
   load check before and after the run cannot see it.

**`ctimes` (the same candidates in mode `timing`, three times, tool m0-4,
quiet GPU):** worst `sim_p99` of three runs, worst of T1 to T3: Jelly K 10
9.27 ms, Jelly K 10 with damping 8.45 ms, Gummy K 9 8.78 ms, Gummy K 10
9.45 ms, Gummy K 10 with damping 9.03 ms (one slow T1 run; T3 8.43 ms),
Rubber K 15 with damping 10.01 ms (fails by 0.01 ms). The spread between
the three runs is 0.1 to 0.5 ms.

**`m0_measure.py paced` (new command):** is a frame slower in play, where
the GPU rests between frames, than back to back as in the bench? Gummy K 10,
five repetitions each, in turn. T3: median 5.77 ms paced against 5.63 ms
(x 1.02), p99 9.19 against 10.75 ms. T2: median 4.99 against 4.68 ms
(x 1.07), p99 7.54 against 7.64 ms. A frame every 16.67 ms costs the same
as back to back. So the start effect is not what play sees in every frame:
it needs a GPU that has rested for more than a second.

**Tool fix (m0-5), not an attempt on the gate:** `timed_pass` now runs
`WARM_AFTER_IDLE` = 60 frames, not timed, between the load reading and the
first timed frame (twice the measured 28 frames). No timed frame is left
out: each of the six timed repetitions holds the whole test with every
impact frame. The result records `warm_after_idle_frames`. The old
`confirm` folders are kept as `confirm1_m04` to `confirm3_m04` and go in the
document. Job `confirmb`: `tests/physics/test_bench.py`, then `confirm`
three times again with tool m0-5.

Decision for the orchestrator (not mine to settle alone): the gate
`sim_p99` is read from runs without the start effect (`ctimes`, and
`confirm` with m0-5). The m0-4 `confirm` runs in mode `full` fail it. Both
are in the document.

### 2026-12-07 04:40 to 05:37 UTC: `confirm` with m0-5, the chosen settings, the last runs

Job `confirmb`: `tests/physics/test_bench.py` 26 passed with the warm-up
change, then `confirm` three times (tool m0-5, quiet GPU, start ratio 0.99
to 1.01, 3 frames over 16.67 ms in 54 runs).

| Candidate | Every gate in every run | Worst `sim_p99` (worst test) | Note |
|---|---|---|---|
| Jelly K 10 | yes | 9.38 ms | chosen |
| Jelly K 10, damping 1 /s | no | 8.34 ms | T2 depth 5.06 mm in one run |
| Gummy K 9 | yes | 9.19 ms | T1 depth 4.83 mm of 5 |
| Gummy K 10 | no | 10.05 ms (T2, one run) | T3 9.57 ms |
| Gummy K 10, damping 1 /s | yes | 8.51 ms | chosen |
| Rubber K 15, damping 1 /s | yes | 9.83 ms | chosen |

`CHOSEN_K` = Jelly 10, Gummy 10, Rubber 15, Dough none. `CHOSEN_DAMPING` =
Jelly 0, Gummy 1, Rubber 1. Rule: the settings that pass every gate in every
run, and of those the lowest worst `sim_p99`.

Job `rest` (tool m0-5):

- `world` (T3 with `comoving=False`): every gate passes on the three
  presets. One-frame error 1.63, 1.19, 2.61 mm.
- `spin` (38.9 rad/s, reported): finite, `I_self` 0, depth at most 0.25 mm,
  one-frame error 1.72, 2.13, 3.27 mm (Rubber over 3 mm). "Launch speed
  held" reads False and does not apply to a spin scene (centre speed
  against the largest vertex speed).
- `floor` (review S4): T1 passes (0.005 mm). T3: 77 of 78 states pass, frame
  42 has 0.39 mm (0.43 mm in the second run) against 0.3 mm. Kinetic energy
  at rest falls: passes. I added a diagnostic to the command for the states
  over the limit (four floors, K 60, 120, 240, against the game's floor at
  K 240): the floors 1e-7, 1e-6 and 1e-5 m agree to 0.026 mm at every K
  (the spread between two runs), and the upstream floor is 0.384 mm away at
  K 60, 0.038 mm at K 120 and 0.026 mm at K 240. The upstream side is not
  converged at K 60 on that state. The check fails as worded. I did not
  change its limit.
- `burst` (T2 and T3, K 15 to 50): two runs had outside load (Rubber K 20
  T3 with 5 frames up to 33.9 ms, Dough K 15 T2 21.94 ms). I moved them to
  `runs/sweeps/burst_outside_load/`, added K 17, 18 and 22 to the ladder and
  ran the missing ones (job `rest2`). `K_burst`: Jelly 18, Gummy 22, Rubber
  25 (highest K with `sim_p99` at most 13.3 ms and no frame over 16.67 ms on
  both tests).
- `t0`: every preset falls flat (0.400 m to 0.143, 0.152, 0.153 m), clean.
- `literal` (0.85 x formula `v_max`: 39.0 and 49.9 m/s): fails on every
  preset (step scale diverges, 571 to 781 crossing pairs, through the wall).
- `recapture`: graph capture 12.5 ms median (9.4 to 18.3), grid rebuild
  2.6 ms, a frame with a recapture 20.0 ms (largest 25.9), with a rebuild
  26.5 ms (largest 28.6). The file says "not clean": its own load reading
  was taken while this process used the GPU. `gpu_quiet.py` read 3 % and
  2.7 GiB just before.
- `spikes`: the only frame over 16.67 ms is frame 0 (116 ms in a new
  process: capture 66.7 ms, grid builds, a host detection; 27 ms for the
  second `Sim`). The default buffers hold the peaks at r_q 20 mm.
- `iself`: 0.37 ms median at rest, 0.61 ms squashed.

Job `rest2`: the floor diagnostic, the burst extras, then the whole suite
with the final code: **144 passed** in 140 s, `verify_vendor.py` clean
(2026-12-07 05:36 UTC).

Attempts, end state. Gate "T3 `I_self` on soft presets": 2 of 4, passed
(step 2 search). Gate `sim_p99`: 2 of 4 used (the co-moving frame: kept; the
`"midrange"` frame: false, not kept). Not attempts: r_q 20 mm and damping
(search axes), fix M1 (ruling), the warm-up of the timed pass after the load
reading (a fix of the measurement, m0-5). No fallback taken.

Decisions for the orchestrator are in section 13 of
`docs/M0_BENCHMARKS.md`. The first one: which confirmation runs count for
`sim_p99` (m0-4 in mode `full` fails on every candidate from the start
effect; m0-5, and mode `timing` with m0-4, pass).

`docs/M0_BENCHMARKS.md` is complete: Status, sections 3, 4.1, 4.4 and 8 to
14 are rewritten with final-path numbers, tables from `scripts/m0_report.py`
(markers `final`, `confirm_m04`, `ctimes`, `confirm`, `s2`, `t0`).
`python scripts/prepush_scan.py --all`: clean.
