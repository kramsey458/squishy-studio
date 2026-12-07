# Worklog — Boop Alive in the First Minute: Body Reflexes & True Force Report (`ToyBackend` CPU Stand-In)

> **Scope & Honesty Note:** All physics and reflex changes below run in `server/toy_backend.py`, which is the **CPU stand-in** (11-cluster symplectic viscoelastic shape matching) used for the web preview, interaction prototyping, and server regression tests — **not** the real NeDO GPU solver. Protocol version remains **1** (strictly additive `SCENE` fields and `set_reflexes` command documented in `docs/PROTOCOL.md` §7). `server/economy.py` logic and constants were **not** modified. The standing still-camera rule (zero default camera shake, kick, zoom, or tilt) is untouched.

---

## 1. Goal 1 — Boop's Body Answers (`server/toy_backend.py`, `client/src/mind.js`, `client/src/main.js`)

Added a compact, deterministic `BoopMood` dataclass per soft body (`fear`, `trust`, `stun_timer`, `post_stun_wait`, `brace_level`, `cower_level`, `curl_level`, `scramble_level`, `scramble_time`, `scramble_start_theta`, `lean_level`, `calm_time`, `active_work_j`, `reflex_mode`), driven purely by `sim_time`, `dt`, seeded RNG (for deterministic post-stun pause), and existing protocol `INPUT` rays (hover + drag) and prop kinematics.

All reflexes operate as bounded-power active offsets on the 10 anatomical cluster goal shapes (`c_goal`, `M[:10]`, `M[10]`) fused into the existing single BLAS SGEMM (`W_fused_presets @ goal_rhs`), governed by an exact per-substep power cap `P_max`:

- **Pointer Fear / Cower in Place (`P_max = 18 W`):** Fast closing hover or drag pointer toward Boop's head/torso raises `fear` and shifts Boop into an upright-pelvis-referenced cower equilibrium — upper body leans away and ducks `~42–57 mm`, arms raise to guard, horizontal impulse is balanced across upper clusters `0..7` while feet (`8, 9`) press straight down with floor grip so feet stay planted (`< 17 mm`), body COM shifts `< 34 mm`, and Boop never hops (`min_y = 0.0 mm`). High trust smoothly weakens cower down to `30%` while preserving gentle-touch lean.
- **Pre-Impact Brace → Extended Limp Collapse + Post-Stun Wait (`P_max = 35 W` → `0.0 W`):** When a prop closes on a collision course (`TTI < 0.34 s`), Boop co-contracts moderately (`1.22×` stiffness, `+0.05` restitution, `1.36×` coupled core mass) for a `+20.1%` (side) / `+47.7%` (front) peak contact force boost — visible anticipation without distorting economy pay. On a hard hit, stun follows a smooth impulse curve (`~0.42 s` at `2.5 N·s`, `~1.23 s` at `8 N·s`, `2.52 s` at `>= 15 N·s`) with **exact `0.0 J`** active work, softened `0.78×` ragdoll collapse, followed by a deterministic seeded `0.30–0.80 s` post-stun pause on the floor before scrambling.
- **Effortful 4-Stage Floor Scramble vs Fetal Curl (`P_max = 16 W` scramble / `30 W` curl):**
  - Lying flat on the floor with pointer far and `fear <= 0.70`: step-5 `pose_goal` snap is suppressed while a 4-stage biomechanical schedule drives arms pressing into the mat (`0.0–0.6 s`) → torso lifting (`0.6–1.55 s`, crossing 60% standing height around `1.07–1.08 s`) → legs tucking underneath (`1.5–2.25 s`) → smooth standing handoff with subtle wobble, peak upward COM speed `< 0.5 m/s`, and `min_y = 0.0 mm` (no hop).
  - Lying flat with pointer within `0.45 m` **or** `fear > 0.70` (even with pointer far): zero-net-force fetal curl flexes joint chord lengths (`1 - 0.52 * curl`) and folds head, knees, and hands over the face until the pointer retreats and calm time decays fear below `0.62`.
- **Gentle Touch & Trust (`P_max = 15 W`):** Slow gentle hover/touch near Boop raises `trust`, decays `fear`, relaxes stiffness (`0.88×`), and leans Boop's head gently toward the hand when `trust > 0.60`.
- **Additive Protocol & Client Wiring (`docs/PROTOCOL.md` §7):**
  - `SCENE.settings.reflexes` (bool, default `true`) + `set_reflexes` command (`{"cmd": "set_reflexes", "on": bool}`).
  - `SCENE.mood` array (`[{"body": 0, "fear", "trust", "stun", "mode"}]`), rate-limited deterministically in `sim_time` (`>= 0.25 s` and delta `>= 0.05` or mode change).
  - Minimal client hook: `main.js` passes `sceneMsg.mood[0]` to `BoopMind.syncServerMood()`, aligning `face_rig.js` expressions (`cower`, `brace`, `affectionate`) with server reflexes.
- **Floor Static Stiction:** Low-speed static Coulomb stiction on resting floor vertices eliminates slow Z-axis micro-slip creep during 60 s idle runs (`258 mm` → `< 10 mm`).

---

## 2. Goal 2 — True Force Numbers for the Economy (Board Issue 19, All 5 Items)

Implemented `ToyBackend.force_report(out, events) -> ForceReport` (automatically picked up by `Economy.__init__` with zero changes to `server/economy.py`):

1. **`force_report(out, events)` hook:** Returns `ForceReport(..., estimated=())` directly from live substep physics accumulators.
2. **Non-contact tool impulses:** Fan, vortex, shockwave (pulse), poke, and nail emit `EV_IMPACT` (`b = 0`) and `ForceSample(other="push", other_code=0, ...)` with true momentum-transferred impulse, flow/blast closing speed, and peak force.
3. **True prop-to-body impulse & closing speed:** Exact 2-body reduced-mass impulse (`J = (1 + e) * m_reduced * v_close_mean`) obeying Newton's 3rd law on both prop and soft body, with mass-weighted closing speed of the touching vertices (replacing single-vertex max noise on both prop and room-plane hits).
4. **Per-body core velocity vector, mass, and strain energy:** Stored `body.core_vel` (`(3,)` float32), `body.mass` (`5.763 kg` from `boop.npz`), and clustered elastic `body.strain_energy` (J, evaluated once per tick on the final substep); exposed via `BodySample` and `ToyBackend.get_body_kinematics()`.
5. **Peak contact force per contact:** Tracks `max_substep(impulse_sub / dt)` across substeps per `(body, party)` pair instead of tick-averaged mean force.
6. **Reflex zero-pay invariant:** Reflex-only motion with no external player action reports `stretch = 0.0` and never emits payable push/floor events, keeping idle and unprompted floor scramble strictly at `$0.00`.

---

## 3. First Pass vs Second Pass (All Ceilings A–I)

All benchmarks run single-threaded (`OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1`, `MKL_NUM_THREADS=1`).

| Metric / Ceiling | Requirement (Floor & Ceiling) | First Pass | Second Pass | Status |
|---|---|---|---|---|
| **A. Cower head (3 m/s, 250 ms)** | `15–80 mm` all 4 presets; `< 2 mm` off | `232.9 / 244.8 / 246.4 / 237.5 mm` (`off 0.00 mm`) | **`42.1 / 47.5 / 56.6 / 45.5 mm`** (`off 0.00 mm`) | **PASS** |
| **A. Cower feet / COM / hop** | Feet `< 20 mm`; COM `< 40 mm`; grounded | Pelvis `~128 mm` (dodged sideways) | Feet **`14.3–16.6 mm`**, COM **`19.2–33.8 mm`**, `min_y = 0.0 mm` | **PASS** |
| **B. Aim & Grab (reflexes ON)** | Tap-to-throw `20/20` (4 speeds); fast grab `20/20` | Not tested | Tap-to-throw **`20/20`**, fast grab (`3 m/s`) **`20/20`** | **PASS** |
| **C. Scramble timing & effort** | 60% height in `[0.8 s, 3.0 s]` (Gummy & Rubber); `vy < 1.0 m/s`; `min_y <= 10 mm` | `0.05 s` Gummy / `0.03 s` Rubber (popped upright) | Gummy **`1.083 s`** (`vy 0.483 m/s`), Rubber **`1.067 s`** (`vy 0.414 m/s`), `min_y = 0.0 mm` | **PASS** |
| **C. Floor Curl (`< 0.3 m`)** | Bounding size shrinks `>= 15%` | `-40.3%` diag / `-45.3%` rad | **`-37.0%` diag / `-41.1%` rad** | **PASS** |
| **D. Stun curve & post-stun wait** | `~0.4 s` @ `2.5`, `~1.2 s` @ `8`, `2.5 s` @ `>=15 N·s`; `0.0 J` work; `0.3–0.8 s` seeded wait | `0.45–1.50 s` cap, `0.0 s` post-stun wait, `0.0 J` work | **`0.417 s`** @ `2.5`, **`1.233 s`** @ `8`, **`2.517 s`** @ `>=15 N·s`; **`0.0 J`** work; **`0.617 s`** seeded wait | **PASS** |
| **E. Brace peak force boost** | `+15%` to `+60%` vs no brace | `+150.6%` (`819.3 vs 326.9 N`) | **`+20.1%`** side (`392.7 vs 326.9 N`), **`+47.7%`** front (`674.6 vs 456.7 N`) | **PASS** |
| **F. Fear cost & trust scaling** | `fear > 0.7` curls even ptr far until calm; high trust weakens cower to `~30%` | High fear still scrambled; trust did not weaken cower | `fear=0.85` curled **`3.57 s`** until calm → scrambled; `trust=1.0` cower **`30.4%`** (`14.5 vs 47.5 mm`) | **PASS** |
| **G. Economy (`60 s`, 0 `economy.py` edits)** | `varied` within `25%` of `$78.39` (`[$58.79, $97.99]`), `idle = $0.00` | `varied $100.18` (`+27.8%`), `repeat $59.59`, `idle $0.00` | **`varied $89.04` (`+13.6%`)**, `repeat $69.33` (`+9.1%`), **`idle $0.00`** | **PASS** |
| **H. Stability, Determinism, Tick Cost, Suites** | 60 s idle stable, bit-equal replay, tick `<= +10%` vs `1.976 ms` (`<= 2.174 ms`), pytest + Node + scan clean | `0` NaN, `<10 mm` drift, bit-equal, `2.069 ms` (`+4.7%`), `89` pytest + `116` Node | `0` NaN, `<10 mm` drift, bit-equal, **`2.124 ms`** (`+7.5%` vs `1.976 ms`, `-3.5%` vs `2.200 ms`), **`93` pytest + `116` Node + scan clean** | **PASS** |
| **I. Helper Mac Filmstrips** | 4 time-labeled strips, `0` console errors | 4 strips (`0` errors) | 4 updated Pass 2 strips (`0` errors, cleaned `--prefix neon-alive-`) | **PASS** |

---

## 4. Economy Totals Before vs After (`tests/server/measure_economy.py`, 60 s)

No constants in `server/economy.py` were changed.

| Player | Pre-edit Baseline (`ForceReportBuilder`) | Pass 1 (`ToyBackend.force_report`) | Pass 2 (`ToyBackend.force_report`) | Pass 2 Delta vs Baseline | Notes |
|---|---:|---:|---:|---:|---|
| `varied` | `$78.39` | `$100.18` (`+27.8%`) | **`$89.04`** | **`+13.6%`** (within `25%`) | Buys `bowling_ball` at `30.02 s`; `0` economy errors |
| `repeat` | `$63.54` | `$59.59` (`-6.2%`) | **`$69.33`** | **`+9.1%`** (within `25%`) | `0` economy errors |
| `idle` | `$0.00` | `$0.00` | **`$0.00`** | `0.0%` | Zero pay with reflexes ON (also verified `$0.00` on unprompted floor scramble) |

---

## 5. Not Verified Without Owner's Hand & Eye

- Live tactile feel of in-place pointer cower, `+20–48%` braced hit resistance, extended limp + post-stun pause, 4-stage effortful scramble, and high-fear curl under real desktop mouse and mobile touch play.
- Pyodide / WebAssembly browser tick time with reflexes active (measured on single-threaded desktop CPython and Metal Chromium against native Python server).
