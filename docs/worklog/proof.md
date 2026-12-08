# Range Proof & High-Impact Fixes (`proof`)

Branch: `proof` (branched from `origin/main` `c6f1c10`, three clean commits per cut scope).

## 1. Brick Viaduct Reliable Clear on Both Launchers (Level Data + Pytest Proof)

**Root cause of the look session's 1-of-2 failure (`preset=2` Rubber, cannon `0.80 @ 24°`, `hold: 34 <= d < 82`):**
At `bricks x = 120.0 m`, `dive_x = 82 m` sat 1 m above a floor-splash dead zone (`76..81 m` landed on the floor at `119.5..119.8 m` just short of the wall; `82 m` barely skimmed in at `y = 1.3 m`). Live IPC polling jitter (~18 ms) tipped half the runs into the `81 m` floor splash, and steeper climbs grazed the `12.4 m` concrete cap.

**Level-data fix (`server/range_flight.py`, zero hidden help/caps):**
- Shifted `bricks`, `cap`, and `viaduct_arch` from `120.0 m -> 117.0 m`, extended `catch_pad` to `116.8..143.5 m`, and shifted `dive_chevron` ground cues to `82, 90, 98 m`.
- Raised `bricks` top from `12.2 m -> 16.0 m` (`cap` `16.2..27.5 m`), keeping the original fan (`x = 62.0 m, radius = 5.5 m, w0 = 61.0`) and wall strength (`1450 N`) unchanged.

**Verified windows (`pytest tests/server/test_range_flight.py tests/server/test_range_hit.py` — 20/20 passed):**
- **Cannon (T3, 24°):** `weak 0.50 -> weak (42.0 m)`, `no_glide -> weak (77.9 m)`, `no_dive -> weak (116.9 m, cap)`, `no_fan -> weak (77.9 m)`, `full 1.00 -> ko (pelvis/crush_launch), clears=[]`. Contiguous clear windows: pull `0.65–0.95` (`0.30`), angle `18–42°` (`24°`), `t_open 0.8–2.0 s` (`1.20 s`), `t_dive 3.2–5.0 s` (`1.80 s`).
- **Sling (Long T3, 32°):** `weak 0.50 -> weak (41.7 m)`, `no_glide -> weak (77.9 m)`, `no_dive -> weak (116.9 m, cap)`, `no_fan -> weak (77.9 m)`, `full 1.00 -> ko (torso/crush_launch), clears=[]`. Contiguous clear windows: pull `0.65–0.85` (`0.20`), angle `18–42°` (`24°`), `t_open 0.8–2.0 s` (`1.20 s`), `t_dive 3.2–5.0 s` (`1.80 s`).
- **Rubber look-session recipe (`preset=2, cannon 0.80 @ 24°, 34 <= d < dx`):** contiguous `dive_x 78–92 m` (`>= 14 m`, `82 m` dead in the safe zone); Finding (a) 17/17 Gummy+Rubber cases pass; live real-GPU browser run cleared at `118.27 m`.

## 2. Near-Miss Crack Pull Band on Glass & Timber (Job 3c)

**Root cause:** On Stage 2 (`glass`), clearing the `3.0 m` divider at `6.0 m` already delivered `> 1500 N >> 840 N`, leaving a `0.00` crack band; on Stage 5 (`shutter`), the narrow `10.5..13.5 m` skip pad and `2.35 m` shelf blocked soft pulls while the first reaching pull exceeded `3200 N >> 1800 N` (`0.00` crack band).

**Level-data fix (`server/range_levels.py`, verified by `test_near_miss_crack_pull_band_on_glass_and_timber_matches_brick`):**
- **Stage 2 Glass:** `divider` `(3.6, 0.0)->(3.6, 1.9)`, `glass` `(4.2, 2.5)->(16.0, 2.5)`, `need_n = 1500.0` -> near-miss crack pull span **`0.14`** (`0.44–0.58`), matching Stage 4 brick (`0.14`, `0.50–0.64`).
- **Stage 5 Timber:** `pad` `(6.5, 0.035)->(15.0, 0.035)`, `shelf` `(22.0, 1.40)->(26.0, 1.40)`, `shelf_post` `(22.1, 0.0)->(22.1, 1.375)`, `shutter` `(24.0, 1.55)->(24.0, 6.5)`, `need_n = 2900.0` -> near-miss crack pull span **`0.22`** (`0.42–0.64`), `>=` Stage 4 brick (`0.14`).
- All 6 stages still clear on all 4 materials and fail on full pull (`test_all_six_stages_clear_window_for_all_four_materials_and_full_pull_fails`).

## 3. Replay Break Dust, Light Debris & Single Sound (Job 3b)

**Fix (`client/src/range_replay.js`, `client/src/range_view.js`, `client/src/range_look/index.js`, `client/src/range_mode.js`, `tests/e2e/test_range_hit.mjs`):**
- `stepReplayBarriers` detects the exact intact-to-broken transition during replay, fires `_break(it, vel)` (24 light debris chunks + `look.debris` -> dust plume/shockwave synced to `view._com`) and plays `sound.breakBarrier(it.mat)` **once** at the replayed break and never before.
- Also records `goalBars` in replay frames (already built before scope cut) so the wall gauge follows replayed time and clears cleanly on `stopReplay`.
- Verified via `node --test tests/e2e/test_range_hit.mjs tests/e2e/test_range_look_pieces.mjs` (8/8 pass) and live real-GPU Chromium capture (`pre_break_sounds_max = 0`, `final_break_sounds = 1`, `max_light_debris = 24`, `max_dust_puffs = 20`, `max_slabs = 10`, `max_cam_delta = 0.0`).

## 4. Pyodide WASM Speed Measurement (Job 2 — Unrepaired per Scope Cut)

Measured in real Pyodide v314.0.8 WASM (Chromium) on unmodified `origin/main` physics across all 8 stages (`s1`–`s6`, `viaduct`, `field`) with physical barrier slabs (`4–10`) and an active detached soft-body limb (`det = 1`):
- **Slowest case:** **`s3` at `20.1 ticks/s` (`mean 49.76 ms`)**; slowest long course **`viaduct` at `50.2 ticks/s` (`mean 19.92 ms`)** (no perf changes committed here per handoff to the performance session; diagnosis noted for them: (1) `room_build.py:966` cap-tip reflection pumps vertices under S3's bell to `43.8 m/s` -> 25 substeps/tick, (2) `toy_backend.py:5373` non-zero `err` on collapsed detached-limb verts triggers `nbr4` + 545 phantom `swept_hits`, (3) `DetachedLimb.step_substep` runs 5×/tick with non-directional Z-wall splitting).

## 5. Real-GPU 1920×1080 Pictures (`tests/e2e/out/proof`)

All 6 captured on RTX 4080 SUPER (0 console/page errors, 0 play-space text) and visually inspected:
- `01_replay_pre_break.jpg`, `02_replay_at_break.jpg`, `03_replay_post_break.jpg`
- `04_nearmiss_glass_s2.png`, `05_nearmiss_timber_s5.png`, `06_viaduct_rubber_break.png`

## What Is Not Proved

- Dropped per cut scope: Job 3d (3D vs 1D slab rotation collider), performance repairs (handed off to the performance session), full Proof 1 (`range_proof.py` progression/economy matrix), full Flight proof (`range_flight_proof.py` Open Field / determinism), Proof 2 (`range_page_proof.py` at 720p/1080p), and non-Range play-room pytest suites.
- Real-GPU audio waveform playback is verified via `sound.breakBarrier` call-count telemetry (`pre_break_sounds_max = 0, final_break_sounds = 1`), not by recording OS audio output.
