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
