# Work log: mac-lab (the two Mac minis), 2026-12-06

The owner lets this project use two Mac minis of the home lab. They serve another
project at the same time, so every job of ours runs under that project's guard,
with hard limits. `scripts/mac_job.py` is the only way in. Nobody writes raw ssh.

## How to use it (for agents)

1. `python scripts/mac_job.py status`: both Macs, their load, memory, disk, free guard slots, and our jobs. Read "a new job of ours: can start" or the reasons why not.
2. Put the job's script in the project (for example `tests/tools_mac/jobs/`). The job sees the pushed files at the same paths, in the folder `~/boop/jobs/<name>/`.
3. `python scripts/mac_job.py run --mac auto --name <name> --push <path> [--push <path> ...] -- python <script> <args>`. A name is 1 to 40 of `[a-z0-9-]`. It returns at once.
4. `auto` takes the M6, then Mac 1. Use `--mac m6` for heavy work. Mac 1 takes only light jobs (2 threads, 3 GB).
5. A refusal (exit 5) is normal: a job of ours runs, the guard has no free slot, or memory is short. Try later. Never work around it.
6. `python scripts/mac_job.py wait <name> --minutes 60`, run in the background. Its exit code is the job's exit code.
7. `python scripts/mac_job.py log <name> --tail 50`: the job's output.
8. `python scripts/mac_job.py fetch <name> out <local dir>`: copy results back (write them to `out/` in the job).
9. `python scripts/mac_job.py stop <name>`: stop a job of ours.
10. `python scripts/mac_job.py clean --older-than-hours 0`: delete finished jobs when you have their results.

## What `mac_job.py` does

- One file, standard library only. It runs on the PC and, as a copy in
  `~/boop/bin/mac_job.py`, on each Mac (system Python 3.9). Each call sends the
  hash of the PC copy. A Mac with another copy gets the new one at once.
- SSH aliases come from `BOOP_MAC_M6` and `BOOP_MAC_MAC1`. Each remote command
  is a fixed list of arguments, each quoted with `shlex.quote`. The user command
  goes over as quoted arguments and runs with no shell. The tests check this with
  commands such as `$(rm -rf ~)` and `x; echo pwned`.
- A push is a tar with no user names. A folder push skips `.git`, `.local`,
  `runs`, `node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.venv`,
  `venv`, `.cache`, `out`, `*.pyc`, symbolic links, and files over 20 MB. A named
  file over 20 MB goes. A named path inside an excluded folder is refused. The
  limit for one push is 300 MB. The Mac extracts regular files only, inside the
  job folder (no `..`, no absolute paths, no links).
- Before a start, the Mac checks all of these: no job of ours runs, the disk has
  25 GB or more free, `~/boop` is under 8 GB, the guard is not off and has no
  hold, the guard has a free slot, no job of the other project waits, the free
  memory is high enough (M6 30 %, Mac 1 40 %), the swap is under 25 %, and the
  load is low enough (M6 8, Mac 1 6). A lock makes two starts at once safe.
- A detached runner (its own session) runs `guard.py run --label "boop: <name>"
  --priority low --wait-s=-1 -- <command>`. With `--wait-s=-1` the guard takes a
  free slot at once or ends with 75. So it never writes a want file, and no
  backfill job of the other project gives up its slot for us. The guard runs the
  job at nice 10 and pauses it when the Mac's memory is short.
- The runner checks the job's processes every 2 s. It stops the job (through the
  guard) when the memory (RSS) passes the cap (M6 5120 MB, Mac 1 3072 MB), when
  the time passes `--max-minutes` (default 120, at most 720), or when a process
  listens on a TCP port that is not loopback (checked each 15 s with `lsof`).
  It writes `.job/log.txt`, `.job/result.json` and, last, `.job/exit_code`.
- The job gets a clean environment: nothing from the ssh session. Threads are
  capped (`OMP_NUM_THREADS` and the others: M6 6, Mac 1 2). PyTorch MPS memory is
  capped (`PYTORCH_MPS_HIGH_WATERMARK_RATIO` M6 0.3, Mac 1 0.15). Caches and temp
  files stay in `~/boop` (`UV_CACHE_DIR`, `UV_PYTHON_INSTALL_DIR`,
  `PLAYWRIGHT_BROWSERS_PATH`, `npm_config_cache`, `XDG_*`, `TORCH_HOME`,
  `TMPDIR` = `.job/tmp`).
- `stop` sends SIGTERM to the runner's process group only after `ps` shows that
  the recorded pid is our runner for that job name.
- Unit tests: `tests/tools_mac/test_mac_job.py`, 63 tests, no network (ssh is faked).

## What is installed where

All in `~/boop/` of the ssh user. Nothing else changed on either Mac.

| Path | What |
|---|---|
| `bin/mac_job.py` | the Mac side of the tool |
| `venv/` | uv venv, Python 3.13.18 (Homebrew's python3.13; uv 0.13.10) |
| `requirements.txt`, `freeze.txt` | the pinned packages, and what is installed |
| `node/` | `playwright` 1.65.2 (npm) |
| `pw/` | Chromium 159.0.8154.6 (Chrome for Testing), Chrome Headless Shell, ffmpeg |
| `cache/` | uv and npm download caches |
| `jobs/<name>/` | one job: the pushed files, `out/`, and `.job/` |

Pinned packages (in `REQUIREMENTS` of `mac_job.py`; resolved for macOS arm64,
Python 3.13): aiohappyeyeballs 2.7.1, aiohttp 3.14.5, aiosignal 1.4.0, attrs
26.1.0, filelock 4.3.3, frozenlist 1.8.0, fsspec 2026.9.0, idna 3.21, jinja2
3.1.6, markupsafe 3.0.4, mpmath 1.3.0, multidict 7.2.1, networkx 3.7, numpy 2.5.5,
propcache 0.5.4, scipy 1.18.1, setuptools 81.0.0, sympy 1.14.0, torch 2.11.0,
typing-extensions 4.16.0, yarl 1.25.1. numpy and scipy are the same versions as
the PC `.venv`.

State: the M6 is set up (1.74 GB). **Mac 1 is not set up**: during the whole
session both of its guard slots held backfill jobs of the other project, and the
tool refused ("no free guard slot"). Run `python scripts/mac_job.py setup --mac
mac1` when `status` shows "can start" for Mac 1. Mac 1 has only
`~/boop/bin/mac_job.py`.

## Measured (2026-12-06, all jobs under the guard on the M6)

The job scripts are in `tests/tools_mac/jobs/`.

### 1. CPU: Boop's linear vibration modes (`boop_modes.py`)

P1 tets, E 80 kPa, Poisson 0.4, lumped mass at 1000 kg/m3, 14 modes with
`eigsh` in shift-invert mode (sigma -10). Six rigid modes at 0 Hz, then 3.028 Hz
on both computers (3.0279, 3.2257, 3.2660, ...: the same values to 4 decimals).

| Mesh | DOF | M6 (6 threads) | PC (6 threads) | M6 peak memory |
|---|---|---|---|---|
| boop.npz | 9,012 | 0.171 s (best of 3) | 0.26 s (best of 3) | 0.23 GB |
| refined once (1 tet into 8) | 60,579 | 5.0 s (eigsh 4.7 s) | 8.15 s (eigsh 7.5 s) | 1.85 GB |
| refined twice | about 420,000 | stopped by the 5 GB cap after 2 s | not run | over 6.4 GB |

The PC timing was taken with no game running, with `runs/BENCH_ACTIVE` absent,
and about 20 % background CPU (launchers and recorders). A first PC run beside a
fresh `BENCH_ACTIVE` was discarded. The first elastic mode moves from 3.028 Hz
to 2.930 Hz with the refinement (the coarse P1 mesh is a little stiff).

### 2. MPS: small-network training (`mps_bench.py`)

An MLP learns `sin(x W)` from synthetic data (Adam, MSE). Steps a second:

| Network | Parameters | Batch | mps | cpu (6 threads) | mps / cpu |
|---|---|---|---|---|---|
| 3 x 256 (main run: mps 120 s, cpu 60 s) | 152 k | 1024 | 1044 | 619 | 1.7 |
| 3 x 256 | 152 k | 256 | 1347 | 1210 | 1.1 |
| 3 x 256 | 152 k | 8192 | 289 | 129 | 2.2 |
| 4 x 1024 | 3.2 M | 1024 | 150 | 74 | 2.0 |
| 4 x 2048 | 12.8 M | 4096 | 12.6 | 6.0 | 2.1 |

Peak memory: process RSS 1.12 GB; MPS driver memory 42 MB for the main run,
1.19 GB for the 12.8 M network. The main run reached a loss of 1e-5.

### 3. WebGL on the Apple GPU (`webgl_frametime.cjs`)

The harness was not changed and not used: its gate mode uses ANGLE D3D11 and
needs NVIDIA, and `--smoke` is software rendering. The probe starts
`tests/e2e/mock_server.py` (loopback only) and opens the client at 1280 x 720
with `?ui=0` in Playwright's headless Chromium with `--use-angle=metal`.

- The renderer is the real GPU: `ANGLE (Apple, ANGLE Metal Renderer: Apple M6,
  Unspecified Version)`, WebGL 2.0, in the default headless shell. No GUI
  session and no system setting were needed. Console errors: 0.
- 30 s of each scene after 3 s of warm-up. The feel reel (`test_feel_reel`
  `action: start`) plays 3.3 s, so the probe starts it again each 3.4 s.

| Pacing | Scene | rAF p50 | p95 | p99 | max | frames over 33 ms |
|---|---|---|---|---|---|---|
| paced (60 Hz) | default | 16.7 ms | 16.7 | 16.8 | 16.8 | 0 of 1798 |
| paced (60 Hz) | feel reel | 16.7 ms | 16.7 | 16.8 | 100.1 | 2 of 1790 |
| unpaced | default | 1.7 ms | 3.1 | 3.2 | 3.8 | 0 of 19203 |
| unpaced | feel reel | 0.4 ms | 3.1 | 3.3 | 49.6 | 16 of 19199 |

"Unpaced" is `--disable-frame-rate-limit --disable-gpu-vsync`. The interval
between rAF callbacks then measures the main-thread cost of a frame. It does not
wait for the GPU to finish, so it is not a GPU frame time. Draw calls 38 to 57,
triangles 4.3 k to 7.6 k. This is NOT a gate number (the gate is on the NVIDIA
card). It is an early reading: on an M6, the client holds 60 Hz with a large
margin. The slow frames of the feel reel are not explained yet.

## What these Macs are good for in this project

Good for:
- CPU work in numpy and scipy: modal analysis, mesh building, offline physics
  checks up to about 60 k DOF in 5 s and 2 GB on the M6. The M6 runs this code
  about 1.5 to 1.6 times faster than the PC's CPU.
- Small-network training on MPS: networks up to about 10 M parameters, batch
  1024 or more, about 2 times the M6's own 6 CPU threads. Under 0.3 of the GPU
  working set and 5 GB of process memory.
- Headless browser tests on a real GPU (Metal): client frame cost, console
  errors, and Apple-GPU differences in the shaders. Each run takes about 2 minutes.

Not good for:
- The physics engine and its gates. NeDO and the project's CUDA physics need an
  NVIDIA GPU. No CUDA on a Mac.
- The client gate. The gate is on the NVIDIA card. A Mac number is a reading only.
- Large jobs: over 5 GB of memory (M6) or 3 GB (Mac 1), more than 6 threads,
  more than 12 hours, or more than one job at a time on a Mac.
- Work when the other project needs the Mac: our job waits for a free slot and
  never asks the other project for one. Mac 1 has had no free slot today.
- Anything with a secret, a GitHub token, a runner, or a port open to the network.

## Doubts

1. The memory cap is a sample. A job can pass it before the next sample: the
   twice-refined mesh reached 7.98 GB with a 5 s sample, then 6.43 GB with the
   2 s sample. Keep a margin. The guard also pauses every job when the Mac's
   free memory is under 10 %.
2. RSS does not count all MPS memory. `PYTORCH_MPS_HIGH_WATERMARK_RATIO` caps
   the PyTorch allocator only.
3. The venv uses Homebrew's `python3.13` (outside `~/boop`). A Homebrew upgrade of
   Python on a Mac can break the venv. Then run `setup` again (uv makes a new
   venv when the version is not 3.13).
4. Chromium can write to `~/Library` (crash reports or preferences) also with
   `TMPDIR` in `~/boop`. I did not look for such files outside `~/boop`.
5. The port check covers TCP listeners only, each 15 s. A listener that lives
   less than 15 s is not seen. Playwright talks to Chromium over a pipe, and the
   mock server binds 127.0.0.1.
6. `mac_job.py` names the guard's absolute path on the Macs (in the shared folder of the
   other project). That is not a user folder, and the pre-push scan is clean.
7. The guard writes one line for each of our jobs to the other project's job
   log, with the label `boop: <name>` (that is how the guard works).
8. The first MPS run failed at once: a high-watermark ratio alone is invalid, and
   PyTorch needs a low watermark under it. Fixed (`PYTORCH_MPS_LOW_WATERMARK_RATIO`).

## Cleanup

```
python scripts/mac_job.py clean --older-than-hours 24      # finished jobs older than a day (default)
python scripts/mac_job.py clean --cache                    # also the uv and npm download caches
python scripts/mac_job.py clean --mac m6 --everything      # all of ~/boop on that Mac (refused while a job of ours runs)
```

After `--everything`, `setup --mac <mac>` makes it all again (about 20 s on the M6).
