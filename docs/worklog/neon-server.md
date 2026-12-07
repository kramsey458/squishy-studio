# Worklog: Real Game Server Shell, Backend Interface, and `ToyBackend`

**Owner:** `neon-server`  
**Date:** 2026-12-06  
**Status:** Server shell (`server/`), backend contract (`server/backend.py`), CPU stand-in (`ToyBackend`), launch scripts (`scripts/run_server.sh`, `scripts/run_server.ps1`), and test suite (`tests/server/`) complete and verified against locked `docs/PROTOCOL.md` v1 and `tests/e2e/protocol_ref.py`.

---

## 1. Architecture (One Page)

The server separates **network/HTTP I/O** from **blocking physics** cleanly with zero global mutable state:

```
  Browser / Test Client
         │  HTTP (/, /healthz)  &  Binary WS (/ws) on 127.0.0.1:<port>
         ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ Main Asyncio Thread  (server/transport.py + server/runtime.py)             │
│  • Immediate HTTP/WS bind (< 1 s) before backend.initialize() finishes     │
│  • Host & Origin enforcement (§1.1), static path/symlink confinement       │
│  • Single controlling client (code 4001 replaces old); limits & rate       │
│    check (<= 64 KiB, <= 240 msg/s -> 4004; bad version -> 4002)            │
│  • Sender task drains reliable FIFO BEFORE popping 1-slot snapshot slot    │
└──────────────────┬───────────────────────────────────▲─────────────────────┘
                   │ _in_queue (lock + wake Event)     │ OutboundMailbox (lock + asyncio.Event)
                   │ (raw bytes, recv_mono)            │ 1) reliable FIFO (NEVER dropped)
                   │                                   │ 2) 1-slot SNAPSHOT (drop -> prepend
                   ▼                                   │    events, set bit 4 + disc/rb flags)
┌──────────────────────────────────────────────────────┴─────────────────────┐
│ Dedicated Simulation Thread "squishy-sim"  (server/core.py)                │
│  • Exclusive owner of ALL PhysicsBackend calls (CUDA context affinity)     │
│  • Tick loop: drain inbound in seq order -> validate/clamp INPUT & COMMAND │
│    -> cmdlog -> substep accumulator (0 substeps legal) -> backend.step()   │
│    -> pick history ring (16 frames) -> pack reliable frames -> mailbox     │
│  • Crash containment: uncaught backend exception -> STATUS {"phase":"error"}│
│  • Pauses & logs when idle (no client); 3 pace modes: wall | free | step   │
│  • Same ServerCore.handle(bytes) entry point drives headless tests/replay  │
└──────────────────┬─────────────────────────────────────────────────────────┘
                   │ server/backend.py (world coordinates, immutable caps)
                   ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ PhysicsBackend: ToyBackend (CPU stand-in today) | NedoBackend (M1 GPU)     │
└────────────────────────────────────────────────────────────────────────────┘
```

### Module Layout

| File | Responsibility |
|---|---|
| `server/protocol.py` | Single source of truth for Protocol v1 constants, `slots=True` dataclasses, single-allocation encoders (`pack_json`, `pack_topology`, `pack_topo_diff`, `pack_vertex_attr`, `pack_snapshot` f32/u16), client decoders, finiteness/ray/depth validation. |
| `server/backend.py` | Minimal complete `PhysicsBackend` ABC and immutable/typed data contracts (`BackendCapabilities`, `ValidatedInput`, `ButtonEdges`, `PickFrame`, `PropPose`, `CommandOutcome`, `BackendSceneState`, `TickOutput`). |
| `server/toy_backend.py` | CPU-only PBD 8-cluster co-rotated shape-matching soft-body stand-in on Boop's real 3,004-vertex tet mesh (`assets/boop/boop.npz`), with 6-plane room contacts, sticky goo, upright pose rig, grab/throw/shift-anchor, pins, poke, shockwave, dynamic/kinematic props with two-way impulses, fans/vortexes, freeze/soften rays, second buddy, and rollback ring buffer. |
| `server/core.py` | Socket-free `ServerCore` state machine: `handle(bytes)` (§3), substep accumulator, 16-frame `view_frame` pick history, unlock/sandbox/busy/test gating, `VERTEX_ATTR` ≤ 10 Hz throttle, `STATS` 4 Hz rolling p50/p99, `METRICS` timing isolation, event deduplication, and `replay_cmdlog`. |
| `server/cmdlog.py` | JSONL command log (`runs/sessions/<stamp>.cmdlog`, §4) and structured log (`runs/server.log`), guaranteed free of absolute paths or user/machine names. |
| `server/transport.py` | Shared `HttpSecurityPolicy` + dual adapters: `WebsocketsTransportServer` (`websockets 17.4` in WSL `lock-full.txt`) and `AiohttpTransportServer` (`aiohttp` in Windows `.venv`), selectable via `--transport auto|websockets|aiohttp` with zero new dependencies. |
| `server/runtime.py` | `GameServer`: dedicated sim thread, `OutboundMailbox`, early HTTP during `initialize()`, `runs/server.json` PID file + §1.1 port selection, slow-client send timeout & safety fuse, clean `SIGTERM`/`SIGINT`/`test_shutdown` exit. |
| `server/__main__.py` | CLI supporting every §5 flag (`--port`, `--pace`, `--test-commands`, `--allow-no-origin`, `--seed`, `--client-dir`, plus `--position-encoding`, `--backend`, `--pid-file`/`--no-pid-file`, `--loading-ms`, `--transport`). |
| `scripts/run_server.sh` | WSL2 foreground entry point (`source scripts/env.sh && exec python -m server "$@"`, LF endings). |
| `scripts/run_server.ps1` | Windows PowerShell foreground entry point using `.venv\Scripts\python.exe`. |

---

## 2. Backend Interface (`server/backend.py`) and Reasoning

The boundary keeps **everything non-physical in the shell** so `NedoBackend` is a thin, pure-physics adapter:

- **Single-thread affinity:** `capabilities()` is a frozen dataclass readable from any thread. Every other method (`initialize`, `apply_input`, `apply_command`, `on_client_disconnect`, `reset_for_seed`, `step`, `get_topology`, `get_vertex_attr`, `get_scene_state`, `compute_metrics`, `shutdown`) runs exclusively on `"squishy-sim"`. CUDA contexts, Warp modules, and captured CUDA graphs never cross threads.
- **World coordinates everywhere:** Positions, velocities, anchors, prop poses, markers, events, and rays are in metres, seconds, kg, N, right-handed **+Y up**. Quaternions are `(x, y, z, w)` unit-length; capsules align along local **+Y**.
- **Array ownership:** Arrays returned in `TickOutput`, `TopologyMsg`, `TopoDiffMsg`, and `VertexAttrMsg` need only stay valid until the next `step()` call on the sim thread. The shell makes read-only copies before pushing across threads or into the 16-frame `PickFrame` ring.
- **Substep pacing belongs to the shell:** The shell accumulates `time_scale * substeps_per_frame` and passes `substeps` (`0` is legal in slow motion) and `dt` to `backend.step(...)`, matching §1.4.
- **`view_frame` picking belongs to the shell:** The shell retains the last 16 ticks' `(frame, topo_epoch, surf_pos, prop_poses)` and hands the matching read-only `PickFrame` directly to `apply_input(...)`.
- **Long pauses (> 100 ms):** The shell passes `busy_cb(busy: bool, detail: str, expected_ms: int)` into `step()`, `apply_command()`, and `reset_for_seed()` so graph recaptures or buffer growth emit `STATUS {"phase": "busy"}` → `{"phase": "ready"}` immediately.

---

## 3. Checklist for Fable (`NedoBackend`)

To wire the real GPU solver (`physics/sim.py` + `GameEnergy` + MuJoCo) without touching the shell:

1. **Subclass `PhysicsBackend`** (e.g. `server/nedo_backend.py`) and add `--backend nedo` in `server/__main__.py` (or open an issue to `neon-server` to wire the flag).
2. **`capabilities()`:** Return `BackendCapabilities(backend_name="nedo-gpu", is_standin=False, build=<git-short-sha>, tearing=..., presets=<surviving>, tools=<surviving>, ...)`. Omit any preset or tool that did not pass its gate.
3. **`initialize(progress_cb)`:** Load Boop mesh, load checkpoint, build `Sim` + `GameEnergy` + MuJoCo model, compile Warp/Triton kernels, reserve contact buffers at 2× measured peak (§12.1), capture CUDA graph, calling `progress_cb(fraction, detail)` at each stage so `/healthz` and the launcher display live first-start compile progress.
4. **Co-moving frame rules (`docs/M0_BENCHMARKS.md` §13):**
   - Always read world state via `Sim.positions`, `Sim.velocity`, `Sim.snapshot()`, `Sim.kinetic_energy()`, `Sim.max_speed()` — never `Sim.state` directly.
   - Shift `GameEnergy` room planes, prop poses, grab targets, and pin targets by `-Sim.frame.offset` per substep, and prop/target velocities by `-Sim.frame.velocity`.
   - Velocity-dependent fields (fan/vortex/drag) must read world velocity (`solver_vel + frame_vel`).
   - Always step via `Sim.step` / `Sim.advance_frame` so the co-moving frame only re-targets at rendered frame boundaries.
   - Rollback ("halve velocity") MUST halve **world** velocity and restore via `Sim.set_state(...)` (which resets the frame and optimizer history).
5. **MuJoCo conversion (§2.4):** Convert MuJoCo quaternions `(w, x, y, z)` → `(x, y, z, w)`, capsule axis local `+Z` → local `+Y`, and body CoM frame → shape geometric centre.
6. **Contacts & events:** Sum impulse per `(party_a, party_b)` across the tick's substeps with impulse-weighted world `pos` and max `rel_speed`. Return `EV_IMPACT` / `EV_PROP_IMPACT` in `TickOutput.events` (shell also deduplicates and filters `< impact_min`).
7. **Busy pauses:** Invoke `busy_cb(True, "Rebuilding CUDA graph", expected_ms)` before any graph recapture, contact-buffer growth, or heal rebuild > 100 ms, and `busy_cb(False, "Ready", 0)` immediately after.
8. **Runtime policies (§12):** Implement the 15-frame `I_self` tangle rollback, NaN/runaway/stretch rollback (`K_burst` for 15 substeps, halved tool forces for 10 substeps), and report `rollback`, `rollback_cause`, `rollback_restored_frame`, `k_iters`, `k_burst`, `i_self`, `contact_pairs`, `contact_rows`, `dat_refreshes`, `overflows`, `grace_pairs`, `gpu_mem_mb` in `TickOutput`.
9. **`compute_metrics()`:** Compute §2.8 metrics (`i_self`, `i_self_grace`, `depth_mm`, `depth_prop_mm`, `inverted`, `volume_ratio`, `upright`, `head_height`, `ke`, `ke_props`, `max_speed`, `tear_progress`, `seam_gap_max_mm`, `grace_pairs`, `grace_s_min_mm`, `n_pieces`, `contact_rows`, `contact_pairs`, `k_iters`, `rollbacks`, `nan`, `step_ratio`, `gpu_mem_mb`). The shell times this call separately into `metrics_ms`.
10. **`on_client_disconnect()`:** Clear grab (no anchor/throw), release held prop (zero velocity), remove bat, stop rays/blade; preserve pins, anchors, emitters, and sticky planes.

---

## 4. Measured Performance

### Shell Cost per Tick (Encode + Loopback WebSocket Send, 1 Client, 3,004 Vertices)

Measured over 500 back-to-back ticks after 50 warmup ticks:

| Environment / Transport | Encoding | Wire Size | Mean | p50 | p95 | p99 |
|---|---|---:|---:|---:|---:|---:|
| WSL2 (`websockets 17.4`) | `f32` | 36,252 B | **0.037 ms** | 0.028 ms | 0.070 ms | 0.378 ms |
| WSL2 (`websockets 17.4`) | `u16` | 18,228 B | **0.044 ms** | 0.036 ms | 0.081 ms | 0.126 ms |
| Windows `.venv` (`aiohttp 3.14.5`) | `f32` | 36,252 B | **0.042 ms** | 0.016 ms | 0.228 ms | 0.314 ms |
| Windows `.venv` (`aiohttp 3.14.5`) | `u16` | 18,228 B | **0.077 ms** | 0.050 ms | 0.210 ms | 0.379 ms |

Pure `pack_snapshot` CPU cost at 3,004 vertices (1,000 iterations): `f32` = **0.026 ms**, `u16` = **0.321 ms** (Windows `.venv`). Both encodings sit **> 12× below 1 ms** end-to-end.

### `ToyBackend` CPU Cost (1 Core, 3,004 Tet Vertices, 5 Substeps/Tick)

- Average tick time (120 ticks at rest): **1.23 ms/tick** (~813 ticks/sec capacity vs 60 Hz = 16.67 ms budget).
- Rest quality: `inverted = 0` (of 12,660 tets), `depth_mm = 0.0`, `volume_ratio = 0.9986`, `upright = True`, `ke = 0.00012 J`.
- 0.6 m drop recovery (2 s): emits honest impact impulses (`0.451, 0.361, 0.133, ... N·s`), recovers upright with `inverted = 0`, `volume_ratio = 0.9990`.

---

## 5. Verification Results

### Unit & Integration Tests (`tests/server/`)

- **Windows `.venv` (`aiohttp` transport):** `pytest tests/server -v` — **17 passed, 1 skipped** (WSL-only `websockets` test) in 2.5 s.
- **WSL2 (`websockets 17.4` transport):** `pytest tests/server -v` — **14 passed, 4 skipped** (Windows `aiohttp` client tests) in 1.2 s.
- Covers: byte-exact match of all encoders against `tests/e2e/protocol_ref.py` and every golden fixture in `tests/e2e/fixtures/*.bin`; Host/Origin/symlink/traversal security; close codes 4001/4002/4004; rate limiting; all 15 normal commands + all 13 test commands; `ToyBackend` pointer tools; `step`-mode seed determinism; `.cmdlog` replay bit-identical verification; slow-motion 0-substep ticks; `OutboundMailbox` event & discontinuity preservation on dropped snapshots; slow-client back-pressure; input latency bookkeeping; `VERTEX_ATTR` 10 Hz throttling; backend crash → `STATUS {"phase":"error"}`; subprocess start, `runs/server.json`, `/healthz`, port-in-use error, and `test_shutdown` clean exit.

### Playwright E2E Smoke (`tests/e2e/harness.py --smoke`, Software Rendering)

Run against `python -m server --test-commands --position-encoding <enc>` (not valid for GPU gates; `runs/BENCH_ACTIVE` verified absent):

- **`f32`:** **15 of 15 applicable checks PASSED**, **0 console errors**, 660 snapshots received, `latency_samples = 45`.
- **`u16`:** **15 of 15 applicable checks PASSED**, **0 console errors**, 686 snapshots received, `latency_samples = 46`.
- **Visual inspection (`filmstrip_session.png`):** Boop stands upright, grabs & stretches smoothly, flies mid-air after throw with impact decals/particles and airborne/dazed face, hangs upside down from head pin + arm shift-anchor, switches cleanly to translucent green Jelly, hides unsupported Tier-4 tear tools (`blade`, `heal`), and resets cleanly.
- **Checks not applicable to `ToyBackend`:**
  - `fake_tear_interior_tris` (false): `harness.py:333` unconditionally invokes mock-only `test_fake_tear` (not in `docs/PROTOCOL.md` §3.2) and `ToyBackend` runs with `tearing: "none"`.
  - Mock-only probe blocks `test_face_scenario` (section 11) and `test_reset_unlocks` (section 12): cleanly skipped by `harness.py` because our real server rejects unknown non-protocol commands with `error: "unknown"`.

### Windows Launcher (`launcher/SquishyStudio.bat`)

Verified with `SQUISHY_SERVER_CMD` pointing to `python -m server --loading-ms 150`: streamed `Loading progress: 60% (Precomputing shape-matching clusters)` → `Server ready on 127.0.0.1:47800` → clean exit code 0.

### Free-Mode Memory Soak (`tests/server/test_soak.py`)

- **WSL2 free-mode soak (`runs/soak_10min.json`):** ran **115.1 s / 14,747 ticks** (128.1 ticks/s with 7,373 dropped-snapshot event merges exercised), then cleanly auto-yielded (`aborted_for_bench: true`) when Fable created `runs/BENCH_ACTIVE` for a GPU timing run.
  - Process RSS: **58.27 → 60.14 MiB** (+3.22%, well under 5%).
  - Note: in that run `tracemalloc.start()` was invoked after warmup, causing ring-buffer array replacements to appear as +2,238 KiB; a follow-up check with `tracemalloc.start()` before warmup confirmed **+10.6 KiB** over 400 ticks (just `_frame_ms_window` filling to `maxlen=300`), i.e. **zero steady-state leak**. `tests/server/test_soak.py` has been updated to start `tracemalloc` before a 320-tick warmup.
- **Unverified (deferred for `runs/BENCH_ACTIVE`):** full unbroken 600 s (10-minute) soak — re-run `python tests/server/test_soak.py --seconds 600` once `runs/BENCH_ACTIVE` clears.

---

## 6. Protocol Notes & Open Items

### For the orchestrator (posted as board issue #7)

1. **Command for a tool omitted from `HELLO.tools` (§2.1, §2.8, §2.9):** §2.8 only defines five error codes (`locked`, `range`, `unknown`, `test_off`, `busy`). Our server returns `error: "locked"` for `heal` when `tearing == "none"`. Confirm whether `"locked"` is canonical or if a future spec note should add `"unsupported"`.
2. **Flag carry-over on dropped `SNAPSHOT` (§1.4 rule 3):** In addition to prepending events and setting `SNAP_FLAG_DROPPED_EVENTS` (bit 4), `OutboundMailbox` carries over `SNAP_FLAG_DISCONTINUITY` (bit 3) and `SNAP_FLAG_ROLLBACK` (bit 2) from dropped snapshots so a slow client never interpolates across a reset or rollback.
3. **Dropped invalid `INPUT` and `last_input_seq` (§1.1 vs §3):** Invalid `INPUT` messages (non-finite float or ray/cam_forward length < 0.5) are dropped without advancing `last_input_seq`, matching §3 ("highest `seq` applied").
4. **Additive backend identity keys (§1.5 rule 3):** `HELLO` and `/healthz` carry `backend` and `backend_standin` (plus `backend_detail` in `HELLO`) so stand-in measurements are unambiguously tagged.

### For the client owner (posted as board issue #6)

- No bugs in `client/` (0 console errors in both encodings).
- In `tests/e2e/harness.py:333`, `fake_tear_interior_tris` unconditionally sends mock-only `test_fake_tear`; gating it on `hello.tearing !== "none"` (and optionally supporting `SQUISHY_SERVER_CMD` in `harness.py` to match `launcher/launch.ps1`) will allow the full harness to exit 0 against any real non-tearing backend.

### Unverified

- Full unbroken 600 s (10-minute) `free`-mode soak: reached 115.1 s (14,747 ticks, RSS +3.22%) before yielding cleanly to `runs/BENCH_ACTIVE`.
- Real GPU physics (`NedoBackend` over `physics/sim.py` + `GameEnergy` + MuJoCo) — waits on Fable's M0 gate and M1 implementation.
- Real-GPU browser E2E latency/frame-time gate (`--smoke` software rendering only today).
- Cold-boot WSL launcher test (deferred to M4 per `docs/STATE.md`).
