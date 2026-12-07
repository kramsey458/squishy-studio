# Squishy Studio — Feel Targets & Engineering Specification

This document translates the owner's goal (*"make the physics tangible and visceral ... the physics must feel impactful and really WOW the user with Boop"*) into concrete moments, script-measurable numbers, ranked requests for the physics/server milestone, and open decisions for the orchestrator.

**Honesty rule:** Boop's on-screen shape is always the simulated surface (`SNAPSHOT.pos`, welded across intact seams). The client never displaces rendered vertices to fake squash or stretch. Visceral weight comes from honest physics deformation amplified by light, shading, contact grounding, directional camera physics, micro-timing, pooled contact matter, reactive audio, and Boop's face.

---

## 1. What "Tangible and Visceral" Means: Nine Key Moments

1. **The drop and the slam:** Falling Boop accelerates toward the floor, braces its face in the final fraction of a second, tightens its contact shadow as height drops to zero, compresses into a wide belly-out pancake at impact with a deep low-end thump + wet slap, directional camera kick into the floor, a subtle dust/droplet skirt, floor ring/splat mark, and a 1–2 frame impact hold on heavy slams.
2. **The squash under a weight:** Under a heavy prop (crate, bowling ball, or T2 weight plate), Boop bulges laterally with near-constant volume, its contact shadow widens to match the footprint, compressed creases deepen in colour/sheen, its face grimaces/strains, and when the weight lifts it rebounds smoothly back to upright.
3. **The grab and the stretch:** Grabbing a limb or cheek feels immediate and meaty — the cursor has zero lag, the picked neighbourhood pulls out smoothly without teleporting or oscillating, stretched skin lightens subtly under tension, `tear_progress` ramps a live rubbery stick-slip creak and worried squinting face as the limit approaches.
4. **The snap back:** Releasing a hard stretch (or cancelling) whips the limb back into the torso with unmistakable elastic recoil — a short whoosh, traveling surface sheen along the ripple, and a brief body jiggle.
5. **The throw and the wall hit:** Flinging Boop transfers pointer intent cleanly into a fast arc with a speed wake trail, air whoosh, gentle camera lead-follow, and pre-impact face bracing; hitting a wall delivers a crisp lateral pancake squash against the plane, wall-normal camera recoil, directional splat/dust burst, panel-resonant smack, and a dazed tumble.
6. **The wobble that follows:** After every slam or wall hit, Boop does not freeze dead like wet clay (unless in Dough). Traveling ripples visibly cross the head, belly, and limbs, highlighted by a strain-rate sheen while the contact shadow pulses subtly until Boop settles and gets up.
7. **The tear:** As tension crosses the limit, stress whitening (`VERTEX_ATTR.damage`) peaks right before the seam splits; the split fires a wet granular rip + pop, an area-scaled burst of skin/interior droplets along the tear normal, a crisp interior foam/gummy face with sharp rim normals, a directional camera jolt, and a shock wince on Boop's face.
8. **The heal:** Reassembly sweeps cleanly up Boop's silhouette with converging teal sparkles, an upward harmonic chime, and a brief joyful relief expression (`^ ^`) covering the topology rebuild.
9. **A prop hit:** Throwing a ball, crate, or bowling ball into Boop (or swinging the bat) reads as real mass exchange — a crisp material-specific knock + soft-body thump, sparks/dust oriented along the hit normal, visible local indentation and deflection on Boop, and a reactive flinch.

---

## 2. Measurable Feel Targets

Every target below can be computed automatically from simulation data (`SNAPSHOT` positions/events, `METRICS`, `boop.npz` rest pose) or client test probes (`performance.now()`, `OfflineAudioContext`, `window.__squishy`).

Reference character: Boop standing height $H_0 = 0.400\text{ m}$, mass $m = 5.76\text{ kg}$, room $x \in [-1.2, 1.2]$, $y \in [0, 1.5]$, $z \in [-0.8, 0.8]$.

### 2.1 Simulation / Physics Feel Targets

| Moment | Metric | Target | How to Measure & Data Source |
|---|---|---|---|
| **Drop & slam** (1.0 m drop, T1) | Peak vertical squash $(H_0 - H_{\min}) / H_0$ | Jelly: **35–55%**; Gummy: **22–38%**; Rubber: **14–26%**; Dough: **12–24%** | Compute $\min_t (\max_v y_v(t) - \min_v y_v(t))$ from `SNAPSHOT.pos` over `[t_impact, t_impact + 0.25 s]`. |
| **Drop & slam** | Peak lateral bulge $W_{\max} / W_0$ (volume honesty) | **1.15–1.45×** (Jelly/Gummy), with `volume_ratio` in **[0.95, 1.05]** at rest | Bounding XZ span from `SNAPSHOT.pos` and `METRICS.volume_ratio`. |
| **Drop & slam** | First rebound height (COM rise above rest COM) | Jelly: **8–22%** of drop; Gummy: **6–18%**; Rubber: **18–35%**; Dough: **< 5%** | Track COM $y(t)$ from `SNAPSHOT.pos` over `[t_impact, t_impact + 0.6 s]`. |
| **Squash under weight** (10× mass, T2) | Peak compression share & recovery time | Compression **23–60%** by preset (M0 T2: Jelly 59%, Gummy 43%, Rubber 30%, Dough 23%); recovers to $\ge 90\%$ height within **0.50 s** of lift | Vertical span of `SNAPSHOT.pos` during hold and post-lift window; `METRICS.depth_mm < 5.0`. |
| **Grab & stretch** | Peak limb stretch ratio under hard pull (before tear) | **1.45–2.20×** rest limb length (stays below 3.5× DAT safety bound) | Distance from pinned/core centroid to grabbed vertex in `SNAPSHOT.pos` vs `TOPOLOGY.rest_pos`. |
| **Snap back** | Recoil peak tip speed & overshoot | Peak return speed $\ge \mathbf{2.5\text{ m/s}}$; at least **1** visible overshoot past rest length on Jelly/Gummy/Rubber | Vertex velocity $(p(t) - p(t-\Delta t))/\Delta t$ from consecutive `SNAPSHOT.pos` after release tick. |
| **Throw & wall hit** (T3, 8.5 m/s) | Wall compression, contact fidelity & bounce | Lateral compression along impact normal **25–50%**; **1–3** wall/floor bounces; `depth_mm < 5.0`, `i_self == 0` | Span along impact normal from `SNAPSHOT.pos`; `METRICS.depth_mm`, `METRICS.i_self`; count `impact` events with `b` in walls `{2,3,4,5}`. |
| **Wobble that follows** | Visible oscillation cycles & decay time to 10% | Jelly: **4–8 cycles**, decay **0.9–1.8 s**; Gummy: **2–5 cycles**, decay **0.5–1.1 s**; Rubber: **2–4 crisp cycles**, decay **0.4–0.9 s**; Dough: **0–1 cycle**, decay **< 0.35 s** | Zero-crossings of $(H(t) - H_{\text{rest}})$ with peak-to-peak $> 4\text{ mm}$ (1% of $H_0$) and envelope time to $10\%$ of peak amplitude in `SNAPSHOT.pos`. |
| **Tear** | Pre-tear warning + clean energy jump | `tear_progress` ramps monotonically through `[0.5, 1.0]` for $\ge 120\text{ ms}$ before split; KE ratio across tear **< 3.0**; `tear` event carries `magnitude` (area) $> 0$ and unit `vec` | Inspect `BodyRecord.tear_progress`, `EVENT_TYPE.TEAR`, and `METRICS.ke` on `t_tear - 1` vs `t_tear + 1`. |
| **Heal** | Clean snap & state restore | `EVENT_TYPE.HEAL` + `SNAP_FLAG.DISCONTINUITY` on rebuild tick; `n_pieces == 1`; rest volume within **2%** | Inspect `SNAPSHOT` flags, `BodyRecord.n_pieces`, and `METRICS.volume_ratio`. |
| **Prop hit** | Impulse transfer & deflection | `impact` + `prop_impact` emitted on contact tick; Boop COM velocity change $\Delta v \ge 0.4\text{ m/s}$ for bowling ball at 4 m/s; `depth_prop_mm < 5.0` | Inspect `EVENT_TYPE.IMPACT` / `PROP_IMPACT`, COM delta from `SNAPSHOT.pos`, `METRICS.depth_prop_mm`. |

### 2.2 Client Response & Perception Targets

| Signal | Target | How to Measure & Data Source |
|---|---|---|
| **Impact-to-audio latency** | **$\le 20\text{ ms}$** from `SNAPSHOT` receipt to Web Audio transient peak (attack 1.5–4 ms) | Compare `snap.recvMs` vs `AudioContext` scheduling time + attack ramp in `SoundSynth._playImpact` (verified in unit test & offline render onset). |
| **Impact-to-camera response** | **First rendered frame** ($\le 16.7\text{ ms}$ on 60 Hz GPU) shows non-zero directional displacement along `-normal` | Sample `CameraFeelRig` displacement at `t = 16.7 ms` after `onEvent(impact)` (unit test + `window.__squishy.getFeelState()`). |
| **Audio loudness vs impulse** | Strictly monotonic: RMS rises by **$\ge 6\text{ dB}$** from light tap ($0.2\text{ N}\cdot\text{s}$) to hard slam ($10\text{ N}\cdot\text{s}$); global peak **$< 0\text{ dBFS}$** (target $\le -0.5\text{ dBFS}$), **0 NaN** | `OfflineAudioContext` sweep across `[0.15, 0.8, 3.0, 10.0] N·s` in `runOfflineAudioRenderTest()` measuring per-window RMS and peak. |
| **Particle & decal scaling** | Monotonic burst count from **4–6** (light tap) up to **28–42** (max slam); pool size strictly bounded across 1,000 impacts (zero growth, zero heap churn) | Unit test firing 1,000 `impact` events into `ParticlePool`, `ShockwavePool`, and `ImpactDecalPool`. |
| **Hit-stop latency safety** | **0 ms** whenever pointer is acting or any body has `BODY_FLAG.GRABBED`; **22–42 ms** max on heavy ungrabbed impacts ($\text{strength} \ge 0.62$); cooldown $\ge 350\text{ ms}$ | Unit test asserting `HitStopController` returns `0` under drag/grab and stays $\le 42\text{ ms}$ on heavy slams; E2E latency probe stays $\le 60\text{ ms}$ p50 / $\le 90\text{ ms}$ p95. |
| **Contact shadow grounding** | Opacity rises monotonically as floor clearance $h \to 0$ (e.g. $h = 0.8\text{ m} \Rightarrow \le 0.14$, $h = 0\text{ m} \Rightarrow \ge 0.52$); shadow footprint tracks body XZ radius | Unit test on `computeContactShadowParams()` and visual check on `filmstrip_feel_reel.png`. |
| **Face anticipation & recovery** | Pre-impact brace triggers when $0 < \text{TTI} < 0.24\text{ s}$ and closing speed $> 2.0\text{ m/s}$; crisp flinch within 1–2 frames of hit; dazed recovery after heavy hit ($\text{strength} \ge 0.65$) | Unit test on `BuddyFaceController` + visual inspection of before/at/after tiles in `filmstrip_feel_reel.png`. |
| **Reduced-motion compliance** | `prefers-reduced-motion: reduce` sets camera kick, FOV pull, hit-stop, and vignette flash to **0** while keeping shadow, strain shading, and audio intact | Unit test + `window.__squishy.setFeelSettings({ reducedMotion: true })`. |
| **Real-GPU performance budget (defaults ON)** | Client frame time p95 **$\le 16.7\text{ ms}$**; input latency p50 **$\le 60\text{ ms}$**, p95 **$\le 90\text{ ms}$**; **0** console errors | Playwright gate run (`harness.py --headed`) on RTX 4080 SUPER once real server is up. |

---

## 3. Requests to the Physics Side (Ranked for Next Milestone)

Constraints respected: `dt = 1/300 s` (5 substeps/frame), `K = 10` passes on Jelly & Gummy (Rubber & Dough need higher `K` and are at risk on the 10 ms frame budget), impact frames are the most expensive (DAT refresh bursts), wire protocol v1 is locked.

### Rank 1 — Accurate, Rich `impact` and `prop_impact` Event Emission
- **What:** Emit `EVENT_TYPE.IMPACT` (type 1) and `EVENT_TYPE.PROP_IMPACT` (type 11) with true substep-summed impulse in $\text{N}\cdot\text{s}$ (`magnitude`), impulse-weighted world contact position (`pos`), unit outward surface normal pointing into the soft body (`vec`), accurate normal+tangential closing speed in $\text{m/s}$ (`param`), and exact party codes (`a`, `b` distinguishing floor `0x10000000`, ceiling `0x10000001`, walls `0x10000002..5`, props `0x20000000 | id`, and soft pieces `0x30000000 | ...`). Keep `HELLO.impact_min = 0.02 N·s`.
- **Why:** The entire client feel layer — directional camera kick, sub-bass thump vs wet slap audio mix, normal-oriented dust/droplets, wall/floor splat decals, hit-stop threshold, and face flinch/daze — is driven 100% by these event fields. Noisy or unit-uncalibrated impulses make light taps feel like bombs or heavy slams feel flat.
- **How to verify:** Headless test dropping Boop from 0.2 m, 1.0 m, and launching at 8.5 m/s into wall `x = +1.2`: assert `impact` fires on the contact tick, `vec` agrees with plane normal within 5°, `magnitude` scales monotonically with impact momentum ($\approx m\Delta v$), and `param` matches pre-impact speed within 20%.

### Rank 2 — Wobblier, Juicier Material Tuning for Jelly & Gummy (and Honest Fate of Rubber/Dough)
- **What:** Keep damping at `0 /s` on Jelly and Gummy (M0 showed `0 /s` already passes and gives cleaner wobble). Test nudging Poisson ratio from `0.40` toward `0.43–0.44` (higher bulk-to-shear ratio = fuller, juicier lateral bulge on squash) and confirm Jelly's Young's modulus (`20–25 kPa`) yields $\ge 4$ visible wobble cycles after a 1 m drop instead of settling in `0.42 s` (M0 T1 lying drop). If Rubber (`200 kPa`) or Dough (`400 kPa`) cannot pass the frame budget even after M0 attempt 2, consider softening Rubber to `140–160 kPa` (still clearly snappier than Gummy's `80 kPa` while needing fewer iterations) or honestly dropping whichever preset misses its gate.
- **Why:** In M0 T1, the lying drop wobble ended in `0.42 s` due to implicit-Euler numerical damping at `dt = 1/300 s`. Since Jelly and Gummy are the two guaranteed-passing presets, making Jelly unmistakably wobbly and Gummy distinctly chewy is the single highest-leverage physics feel win.
- **How to verify:** Run T1 drop script measuring peak squash %, lateral bulge ratio, first bounce height, and wobble cycle count/decay time against §2.1 targets, plus M0 convergence & `sim_p99` gates.

### Rank 3 — Strong, Responsive Grab Spring & Clean Throw Release Assist
- **What:** Tune the grab spring stiffness to the highest value that passes the §7 spring gate, with a well-shaped Gaussian rest-space neighbourhood radius (~6–8 cm) so pulling a limb stretches the whole limb organically instead of tenting 3 vertices. On release, compute the 3-tick release velocity (`§3.1`) cleanly up to `speed_cap = 8.5 m/s` and avoid damping it on the release tick; optionally ensure cursor depth-plane drags don't lose velocity if the user releases 1 tick after stopping mouse movement (peak of last 3 ticks vs finite difference).
- **Why:** Grab-and-throw is the #1 loop in a physics toy sandbox. If the grab spring is mushy or throws drop speed on release, Boop never hits walls fast enough to trigger the best slams.
- **How to verify:** Scripted grab-pull-release test: assert limb stretches $\ge 1.5\times$ before release, release COM speed reaches $\ge 75\%$ of target velocity up to `8.5 m/s`, and `I_self == 0` throughout.

### Rank 4 — Targeted Adaptive `K_burst` Within the Impact Frame Budget
- **What:** Use `K_base = 10` for idle/flight and engage `K_burst` (e.g. `14–16`, pending M0 `burst` grid) strictly on high-energy impact frames (`max_speed > 3.5 m/s` in contact, heavy prop contact, or active tear commit) — paired with M0 attempt 2 (`frame_velocity = "midrange"`) so impact frames stay under `sim_p99 <= 12 ms`.
- **Why:** Impact frames are both the most visually scrutinized frames (peak squash right against the wall/floor) and the ones where low `K` causes visible penetration or damped rebound.
- **How to verify:** M0/M1 `burst` sweep on T2 and T3 confirming `depth < 5 mm`, `I_self == 0`, one-frame error $\le 3\text{ mm}$, and `sim_p99 <= 12 ms`.

### Rank 5 — Alive Pose Rig & Expressive State Transitions (`EVENT_TYPE.STATE`)
- **What:** Drive `BodyRecord.state` (`0..10`), `BODY_FLAG.POSE_ACTIVE`, `BODY_FLAG.GRABBED`, `BODY_FLAG.SUPPORT`, and `EVENT_TYPE.STATE` transitions cleanly from live physics:
  - Drop pose weights to `0` (`limp`/`flinch`/`dazed`) on impacts above `2.5 N·s`, fast throws (`core_speed > 3.0 m/s` -> `airborne`), or tears, so Boop ragdolls honestly through the tumble.
  - Transition `flinch (3)` -> `dazed (4)` for ~0.8–1.2 s after heavy slams (`> 5 N·s`), then ramp pose weights smoothly up during `get_up (5)` once settled (`core_speed < 0.25 m/s` and touching support), ending with a brief `happy (10)` chirp after `heal` or gentle patting.
- **Why:** The client face and voice chirps already support all 11 states; timely ragdoll-to-recovery transitions make Boop feel alive rather than a rigid mannequin or permanently dead blob.
- **How to verify:** Headless T1/T3 state-trace test asserting `airborne -> flinch -> dazed -> get_up -> idle` sequence on a 8.5 m/s wall slam and upright recovery within `2.0 s` (T1).

### Rank 6 — Smooth `tear_progress` & Localized `VERTEX_ATTR.damage` Telegraphing
- **What:** Stream smooth, rising `BodyRecord.tear_progress` (0 to 1+) and update `VERTEX_ATTR` `damage` (up to 10 Hz) on vertices around high-stretch tets well before the split threshold (starting around 40% of tear stretch), and emit accurate `tear` (`magnitude` = new area in $\text{m}^2$, `vec` = split normal) and `sliver` (`vec` = mean velocity, `magnitude` = volume) events.
- **Why:** Stress whitening + escalating creak audio + squinting worried face build tactile tension right before a tear pops.
- **How to verify:** Pin-and-pull test asserting `tear_progress` crosses `0.3`, `0.6`, `0.9` on separate ticks before `EVENT_TYPE.TEAR` and `vattr[:, 3]` rises locally around the pulled seam.

### Rank 7 — Silky `set_time_scale` Slow Motion & Expressive Prop Mass/Restitution
- **What:** Keep `set_time_scale` smooth down to `0.15–0.25×` (substep accumulator per §1.4) so wobbles and wall squashes can be savoured in slow-mo; tune MuJoCo prop masses and restitution within the explicit coupling bound ($\sqrt{k_{\text{total}}/m_{\text{prop}}}\,\Delta t < 0.5$) so the bouncy ball rebounds briskly while the bowling ball feels unmistakably heavy.
- **Why:** Contrasting light/bouncy props against heavy crushing props doubles the tactile variety of the room.
- **How to verify:** T5 prop suite checking `depth_prop_mm < 5 mm`, zero energy gain at rest, and distinct Boop COM impulse per prop kind.

---

## 4. Requests to the Orchestrator

1. **No protocol v1 change required right now.** Everything in Part B works cleanly inside the locked v1 protocol by combining `impact`/`prop_impact`/`tear`/`sliver`/`heal` events with client-derived vertex strain, COM velocity, surface proximity, and local replay buffering.
2. **Optional future v1-compatible extension (low priority, defer unless needed):** If multi-body or multi-piece scenes later benefit from exact server-side COM velocity or per-piece mass (for more accurate piece-size audio pitch and motion trails on detached limbs), those can be added cleanly as a trailing `SNAPSHOT` extension section (§1.5 rule 2) without changing the protocol version byte. Not blocking.
3. **Decision needed after M0 GPU timing finishes:** Confirm whether Rubber and Dough stay in `HELLO.presets` (potentially with Rubber softened slightly if needed) or are trimmed to the presets that pass `sim_p99 <= 10 ms`. The client adapts automatically to `HELLO.presets`.
4. **Decision on client-side micro hit-stop & instant slow-mo replay:** Part B implements a latency-safe 22–42 ms client-side impact hold (strictly disabled while dragging/acting and under `prefers-reduced-motion`) plus an opt-in local 0.25× replay of the last heavy impact (`L` key / Settings button, cancelled immediately on any pointer action). Confirm during real-GPU playtesting whether the default hit-stop duration feels punchy or should be tuned lighter/stronger.
5. **Real-GPU E2E gate verification owed:** Once `runs/BENCH_ACTIVE` clears and the real server is ready, run `harness.py --headed` on the RTX 4080 SUPER with the feel layer defaults ON to verify real-GPU frame time p95 $\le 16.7\text{ ms}$, input latency p50 $\le 60\text{ ms}$ / p95 $\le 90\text{ ms}$, and visual filmstrip quality on live physics.

---

## 5. Wired Senses Layer & Game-Feel Talks Adoption (Board Issues 8 & 12)

All six Boop Senses (`pseudoHaptics`, `modalAudio`, `vocalTract`, `mind`, `strainWrinkles`, `skinWaves`) plus a master **Boop Senses (All)** switch are wired in the client (all default ON; turning Master OFF restores exact pre-senses behaviour, pinned by `tests/e2e/test_senses_wiring.mjs`). All relative module/asset URLs (`new URL(..., import.meta.url)`) work under both root and sub-path static hosting.

### 5.1 Adopted from Board Issue 8 (Three Game-Feel Talks)
1. **Hit pause near 20 ms scaled with impulse:** `HitStopController` (`client/src/feel_logic.js`) keeps light taps (`strength < 0.50`) at `0 ms`, triggers `~20 ms` on medium-hard hits (`strength = 0.60`), and scales monotonically up to `42 ms` on extreme slams — strictly `0 ms` while acting/grabbed or under `prefers-reduced-motion`, locked atomically on the deepest-squash snapshot.
2. **Trauma-driven 3D rotational camera shake:** `CameraFeelRig` adds `trauma` in `[0, 1]` (`+0.10..0.20` on light hits, `+0.50` on hard slams), decays linearly (`1.35 /s`), computes `shake = trauma^2`, and applies **rotation-only** 3D pitch/yaw/roll (`±3.2° / ±3.2° / ±4.2°` max) driven by smooth 1D Hermite noise with independent integer seeds per axis (`101`, `202`, `303`) so the camera never clips into room walls.
3. **HUD Shake-Off switch:** `#set-camera-shake` ("Camera Shake & Punch") disables both directional kick and trauma rotational shake immediately.
4. **Hard-hit low-frequency boost:** `ModalSynthDSP` (`client/src/modal_synth_core.js`) adds up to **+12 dB** (`4.0×`) sub-bass chest-thump drive on hard hits (`impulse >= 2.0 N·s`), paired with sub-thump reinforcement in `SoundSynth._playImpact` and protected by `SoundSynth`'s master `DynamicsCompressor` + `0.88` soft `WaveShaper` limiter.
5. **Time-step-scaled 10% easing:** `CameraFeelRig` throw lead-follow uses exact `1 - (1 - 0.10)^(dt * 60)` easing (dt-invariant across 30 / 60 / 120 Hz to `< 1e-5`).
6. **Minimal pointer-to-grab latency:** `InputController` sends `INPUT` synchronously on `pointerdown`/`pointermove` with zero buffering and snaps the virtual cursor to the raw pointer on `pointerdown`. Measured live on Metal Chromium: **15.9 ms p50 / 25.8 ms p95** (`2` sim frames) on `mock_server` and **25.2 ms p50 / 26.7 ms p95** (`2` sim frames p50, `3` p95) on `python -m server --backend toy`.

### 5.2 Adopted from Board Issue 12 (Pseudo-Haptics Stiffness JND)
- `PRESET_HAPTIC_PROFILE` (`client/src/pseudo_haptics.js`) now orders displayed stiffness (`1 / loadGain`) strictly in Young's modulus $E$ order (**Jelly 25 kPa < Gummy 80 kPa < Rubber 200 kPa < Dough 400 kPa**) with **+30.7% to +36.4%** stiffness spacing between every adjacent pair across `2–20 cm` extensions (> **2.3×** the 13.4% JND of Lécuyer et al. 2000, incorporating the ~9% PSE stiffening bias), plus bounded live body-stiffness modulation (`[0.82, 1.28]`) estimated from grab-marker spring extension vs held-point travel. At `10 cm` extension: Jelly `0.862`, Gummy `0.645` (+33.6%), Rubber `0.485` (+32.9%), Dough `0.370` (+31.1%).

### 5.3 Mind World-Reset Memory Policy (`client/src/mind.js`)
- On a world reset (`cmd: "reset"`), `BoopMind.onWorldReset()` clears acute physical shock (`injury`, `flinchTimer`, `stun`, `dizzy`, `fatigue`, `sulkTimer`) so Boop starts physically fresh in the reset room, while **preserving episodic tool memory** (`toolThreat`, `toolAffinity`, `episodes`) and retaining **70% of learned trust** (blended 30% toward neutral `0.55`). Equipping a blade after tearing Boop and hitting Reset still makes Boop cower and avert his eyes (`toolThreat[BLADE] = 0.72`).

### 5.4 Measured Performance & Audio Levels (Wired Senses)
| Measurement | Result | Source / Artifact |
|---|---|---|
| Node test suite (all client + senses + skin waves + wiring) | **76 / 76 pass** (2.25 s) | `tests/e2e/test_*.mjs` |
| Play-sequence WAV (modal + vocal + mind cues via `0.88` limiter) | Peak **-4.09 dBFS** (0 clipping, 0 NaN), RMS **-20.54 dBFS** (`0.0940`), hard-slam `<150 Hz` boost **+34.9 dB** vs light tap | `tests/e2e/out/play_sequence_senses.wav` |
| Metal GPU frame time — `mock_server` (Senses OFF -> ON) | `p50 16.7 -> 16.7 ms`, `p95 16.8 -> 16.7 ms` (0 console errors) | `tests/e2e/out/senses_e2e_report.json` |
| Metal GPU frame time — real server `toy` (Senses OFF -> ON) | `p50 16.7 -> 16.7 ms`, `p95 16.8 -> 16.7 ms` (0 console errors) | `tests/e2e/out/senses_e2e_report.json` |
| Strain wrinkles (`PrincipalStrainField`) per-frame cost | **0.145 ms** Node / **0.2–0.6 ms** browser Metal | `client/src/strain_wrinkles.js` |
| Impact skin waves (`SkinWaves`) per-frame cost | **0.13 ms** CPU (1..4 waves); **GLSL shader** auto-engaged above 4 waves | `client/src/skin_waves.js` |
| Mind-at-work filmstrip (idle -> pet -> slap -> sulk -> forgive) | 5-panel close-up verified visually, 0 errors | `tests/e2e/out/filmstrip_mind_story.png` |

---

## 6. Standing Still-Camera Rule & Paper Program Feel Targets (Board Issue 14, Papers 15 & 17)

### 6.1 Owner's Standing Rule: The Player's View Stays Still by Default (Board Issue 14)
- **Rule:** No motion of the player's camera by default — zero directional camera kick, zero rotational shake, zero FOV zoom punch, zero roll tilt, and zero throw lead-follow unless the player explicitly opts into **Camera Shake & Punch** (`#set-camera-shake`, default **OFF**; `createDefaultFeelSettings().cameraShake === false`, storage key `squishy_studio_feel_v2`, pinned by `tests/e2e/test_feel_layer.mjs`).
- Any new whole-screen motion or screen-wide effect (shake, zoom, tilt, strong flash, slow motion, phone vibration pattern) MUST ship **OFF by default** until the owner tries it.
- **Where impact feel lives instead:** Every ounce of tactile impact comes from **Boop and the world** — honest volumetric squash/bulge, high-resolution Phong skin silhouette & normals, sharp skin-wave ripples, strain shading & micro-wrinkles, continuous + modal body sound, pooled directional particles/decals, and localized bounce lighting.
- **Fitted still view (2026-12-06):** The default view does not follow Boop. It is fitted to the room box from HELLO, the viewport and the safe area that the HUD leaves (`client/src/camera_fit.js`, `client/src/view_framing.js`): every place that Boop can reach is in the picture and never behind the HUD. It is fitted again only on resize and orientation change. If the player turns or zooms the view by hand and a part of Boop leaves the safe area, a small edge arrow points to Boop; after 3 s off-screen with no input, a "Find Boop" button returns to the fitted view in one cut. Reset does the same. Camera Shake & Punch (opt-in) works on top of the fitted pose.
- **The room follows the screen (2026-12-06):** The web preview picks the room once, at start, from the free space of the screen (`pickRoom()` in `client/src/camera_fit.js`): a portrait screen gets a narrower room (width 1.3 m to 2.4 m, height 1.5 m to 2.6 m), so Boop is larger in the fitted still view. A landscape screen keeps the room 2.4 x 1.5 m. The room stays for the session: a rotation or a resize only fits the view again.

### 6.2 Paper 15 — Complete Voice of Matter (Continuous Contact & Barycentric Modal Gains)
- **Barycentric mode-shape blending (`client/src/modal_gains.js`):** Modal gains interpolate continuously over Boop's surface triangles (`w0*Phi[v0] + w1*Phi[v1] + w2*Phi[v2]`), eliminating discrete vertex-switch timbre jumps.
- **Click-free position slewing:** Contact modal gains slew at audio rate (`tau = 12 ms`), keeping max sample-to-sample jump `< 0.05` (measured `0.00449` vs `0.00276` steady state) even across abrupt contact teleports.
- **Continuous sliding & rolling (`client/src/contact_sound.js`):** Fractal `1/f^beta` surface profile through a speed-scaled reson bandpass + rolling low-pass filter feeds the exact same modal resonator bank:
  - Sliding RMS rises monotonically with both contact speed (`0.1 -> 2.0 m/s`) and normal force (`10 -> 120 N`); spectral centroid rises monotonically over `0.1, 0.3, 1.0 m/s`.
  - Resting contact (`v < 0.02 m/s`) is strictly silent (`peak == 0`).
  - Silence within `100 ms` after contact ends on all 4 presets (measured `-144.8` to `-184.5 dBFS`).
  - Two-rate dynamics-force low-pass suppresses 60 Hz per-tick re-strikes so energy in `60 Hz +- 2 Hz` stays `< -40 dB` (measured `-46.43 dB` Gummy, `-41.12 dB` Dough).
  - Hard-hit micro-collision bursts within `15 ms` on Rubber & frost; dynamic mode budget (`setActiveModes`).
  - All senses active simultaneously through the soft limiter stay `< 0 dBFS` (measured `-2.13 dBFS`, `0 NaN`); AudioWorklet cost stays `< 10%` of one 48 kHz quantum (measured `34.7 us` = `1.30%` of `2666.7 us`).

### 6.3 Paper 17 — High-Resolution Phong Embedded Skin (`client/src/phong_skin.js`)
- **Geometry:** Loop-subdivided fine skin (`48,832` triangles, `24,418` vertices) embedded in Boop's `12,660` rest tetrahedra (`client/assets/boop_phong_skin.bin`, `2.44 MB`).
- **Accuracy:** Reproduces every affine/linear map to float32 round-off (`8.46e-8 m` full 3,004; `2.83e-6 m` positive Max-Entropy surface-only reconstruction), beats linear tet interpolation by **5.11x** on bend, **4.29x** on twist, and **4.50x** on pinch Kelvinlet (`L2`), with C0-continuous cofactor normals across every shared tet face (`2.54e-16` jump) and `0.33–0.39 ms` CPU update cost in Node.
- **Tears & multi-body policy:** Falls back seamlessly to the live coarse skin on `TOPO_DIFF` / torn pieces or multi-body scenes, and re-engages automatically on `heal` / `reset`.
- **Real-GPU verification & Settings switch:** `#set-sense-phong` ("High-Res Phong Skin") ships **ON by default** after real-GPU Metal Chromium verification held **60.00 FPS** (`dtMean = 16.667 ms`, `p50 = 16.7 ms`, `p95 = 16.8 ms` at `56,518` scene tris vs `16.666 ms` / `16.7 ms` / `16.7 ms` coarse, `0.865 ms` mean JS CPU, `0` console errors, `modalWorkletLoaded: true`, 5-panel close-up squash filmstrip verified cleanly).

---

## 7. Visceral Matter, Physical Nail & Force-Sensitive Hand Targets (CPU Stand-In Baseline & Real-Solver Floor)

Following the owner's first live playtest (*"physics needs to be more visceral/violent. pin doesnt really make sense. ball and crate need to be easier to aim... and the mouse needs to be more forceful if i go fast"*), `server/toy_backend.py` (CPU stand-in) was upgraded to an 11-cluster symplectic viscoelastic solver with Neo-Hookean Lamé volume bulge, physical breakable nails, and cursor-speed-scaled hand force (`docs/worklog/neon-visceral.md`). **The real NeDO GPU solver must match or exceed these measured stand-in floors** (while preserving the §6.1 still-camera rule — all impact feel lives in Boop and the room, not camera shake):

### 7.1 Visceral Deformation, Ring Time & Prop Impact Floor (`tests/server/measure_visceral.py`)
| Metric | Floor (Real GPU Solver Must Match or Beat) | CPU Stand-In Measured (`visceral_after.json`) |
|---|---|---|
| 10 m/s wall slam axial compression (Jelly / Gummy) | `>= 35%` (target `50–70%`) with clear sideways bulge (`>= 25%`) | Jelly `64.7%` comp / `51.2%` bulge; Gummy `66.1%` / `45.0%` |
| 10 m/s wall slam (Rubber / Dough) | Rubber snaps back (`>= 40%` comp, `>= 25%` bulge); Dough splats deeply (`>= 60%` comp, low rebound `< 0.25`) | Rubber `62.7%` / `31.9%` (`0.38` rebound); Dough `81.5%` / `35.4%` (`0.18` rebound) |
| 1.2 m floor drop splat | `>= 35%` axial squash + `>= 15%` radial spread on Jelly/Gummy/Dough; Rubber bounces cleanly | Jelly `68.3%` / `47.1%`; Gummy `61.7%` / `25.3%`; Rubber `49.9%` / `20.0%` (`0.54` rebound); Dough `60.2%` / `15.8%` |
| Pure elastic ring time (10% envelope, zero-g squash) | **Jelly `~2.0 s`**, **Gummy `~1.0 s`**, **Rubber `~0.6 s`**, **Dough `~0.2 s`** (strict monotonic ordering) | Jelly `1.95 s`, Gummy `0.92 s`, Rubber `0.65 s`, Dough `0.12 s` |
| Ragdoll limb whip (10 m/s wall & fast shake) | `>= 150 mm` relative limb excursion; ears/arms/legs visibly trail and snap past on stops | Wall: `209–280 mm`; Fast shake: `237–381 mm` |
| Traveling deformation wave | Visible front-to-back ripple across body (`16–40 ms` lag) | `16.7–33.3 ms` front-to-back lag |
| 8 m/s bowling ball strike (`7.5 kg`) | Body visibly folds around ball (`>= 50–100 mm`) and launches `>= 1.0 m` | Fold `80.3–154.3 mm`; displacement `1.12–1.15 m` |
| Violent-play stability soak (60 s / 3,600 ticks) | `0` NaN, `0` explosion, `0` wall sticking/penetration under random violent throws, shakes, nails & props | Pass (`tests/server/test_visceral_and_nail.py`) |

### 7.2 Force-Sensitive Hand Floor (World-Space Cursor Speed `0.5 / 2.0 / 5.0 / 10.0 m/s`)
- **Monotonic power curve (no early flat cap):** Both grab-release speed and poke impact must scale continuously with pointer speed from gentle manipulation at `0.5 m/s` to violent throws (`>= 10 m/s` body release) and body-ripple slaps at `10 m/s`:
  - **Grab release COM speed (Gummy):** `0.45 -> 2.11 -> 6.94 -> 14.02 m/s` (peak deform `29.0% -> 96.2%`).
  - **Poke/slap COM speed (Gummy):** `0.20 -> 0.96 -> 3.93 -> 8.68 m/s` (peak deform `2.3% -> 54.8%`).
- **Stability at variable client frame rates:** Velocity-scaled grab springs must remain unconditionally stable at 20, 30, and 60 Hz client send rates.

### 7.3 Physical Nail Tool (`tool = 2`, Label `"Nail"`)
- **Hold & hang:** Nails a flesh neighborhood to the clicked point (snapping onto a room plane within `6 cm`) so Boop visibly hangs, stretches taut, and swings like flesh on a peg. Click near a nail head to remove it.
- **Tension readout & rip-out pop:** Elastic stretch drives vertex stress whitening (`vattr[:, 3]`) and client 3D nail visual strain (taut amber-to-crimson cord + quivering head/stress ring in `client/src/gizmos.js`). Exceeding the force threshold rips the nail free with a recoil wave and emits existing protocol v1 `EV_TOOL` + `EV_IMPACT` events (zero protocol change).

### 7.4 Material-Driven Shape Recovery & Anti-Pancake Floor (`recover_tau_s`, Gates S1–S9)
After any hit (tap bowling ball, full-charged 32 m/s bowling ball, 14 m/s wall slam) or 1.2 m flat back/face drop, Boop **never collapses into a flat floor pancake** and always recovers according to material physics — strictly ordered **Rubber < Jelly < Gummy < Dough** and driven by the per-preset data field `recover_tau_s` in `_PRESET_PARAMS` (`server/toy_backend.py`) so the real GPU solver presets consume the same table:

| Material (Preset) | `recover_tau_s` | Material Character | Target Volume Recovery (`>= 0.97`) | Target Shape RMS (`< 5%` of $H_0$) | Target Head Up (`>= 50%` standing) | Stand-In Measured (`measure_recovery.py`, 5 seeds × 3 hits) |
|---|---:|---|---|---|---|---|
| **Rubber (`2`)** | `0.25 s` | Elastic, high resilience; crisp snap-back | `<= 0.6 s` (post-bounce; see note) | `<= 1.0 s` | `<= 1.5 s` | Mean `firstRec = 0.81 s`, `volBack = 0.96 s`, `shapeBack = 0.55 s`, `v3 = 0.988–0.996` |
| **Jelly (`0`)** | `0.55 s` | Elastic, low damping; juicy wobble back | `<= 1.2 s` | `<= 2.5 s` | `<= 2.5 s` | Mean `firstRec = 1.15 s`, `volBack = 1.93 s`, `shapeBack = 1.15 s`, `v3 = 0.986–0.999` |
| **Gummy (`1`)** | `0.95 s` | Viscoelastic creep; slow ooze back, minimal ring | `2.0–3.0 s` | `<= 3.5 s` | `<= 4.0 s` | Mean `firstRec = 2.32 s`, `volBack = 2.80 s`, `shapeBack = 0.72 s`, `v3 = 0.962–0.989` |
| **Dough (`3`)** | `2.45 s` | Viscoplastic; holds visible dent, rises slowly | `0.80–0.95` at `3 s`, `>= 0.97` by `8 s` | `<= 10.0 s` | `<= 10.0 s` | Mean `firstRec = 4.73 s`, `volBack = 5.11 s`, `shapeBack = 0.38 s`, `v3 = 0.877–0.962`, `v8 = 0.980–0.992` |

- **Note on ballistic bounce vs material recovery:** Under violent `32 m/s` bowling ball strikes and `14 m/s` wall slams, high-restitution Rubber (`e = 0.80`) and Jelly (`e = 0.45`) experience a second ballistic floor landing at `t = 0.45–0.95 s` after the initial impact; strict "stays `>= 0.97` forever after `t`" (`volBack`) therefore includes flight + secondary landing time, while the material elastic recovery itself preserves strict **Rubber < Jelly < Gummy < Dough** ordering across every metric (`recover_tau_s`, `firstRec`, `volBack`, `v3`, and `headUp`).
- **Anti-pancake & get-up floor (Gates S7–S8):** At rest on the floor after any hit or 1.2 m flat back/face drop, **torso thickness and height above floor `>= 60%` of rest**, **every limb thickness `>= 60%` of rest**, and **default-camera silhouette area `>= 70%` of rest** (stand-in measured across all 20 cells × 5 seeds = 100 runs: torso thickness `0.99–1.00`, torso height `0.96–0.98`, limb thickness `0.99–1.00`, silhouette `0.89–0.99`). Peak impact squash, min volume during impact, and peak force remain within `5%` of baseline (`0.00%–2.42%` measured, Gate S2).



---

## 8. Sound: Crisp, Not Spammy (Owner Request, 2026-12-07)

The owner said the sound was loud, screechy, spammy and not crisp or tactile. The rule is restraint: fewer, shorter, lower and softer sounds, and each sound is tied to something the player did. This section replaces the master chain of §5.1 item 4 and §5.4 (the old `0.88` limiter). Code: `client/src/audio.js`. Tests: `tests/e2e/test_sound_budget.mjs`.

### 8.1 Rules

1. **Four families sound by default.**
   - **Contact:** one short hit for each real impact. A sine body falls from 70–400 Hz to 60–300 Hz, and a noise click sits in a 0.5–2.8 kHz band. Small hits end in 110 ms or less. Only hits over +1 dB add a low tail of 0.12–0.30 s. A prop hit is a rigid knock: its tonal partials are under 1.1 kHz, and its click is at 1–2.6 kHz. Under each Boop hit, the modal synth adds the body sound for the hit location, at the same moment and size.
   - **Stretch:** a quiet, low creak. It is a noise band of 190–300 Hz, cut into stick-slip grains. It sounds only while a high strain changes: the smoothed `tear_progress` is over 0.6 and its rate is over 0.6/s. A strain that is held still makes no sound. A tear is a short, low rip under 1.1 kHz with a low pop.
   - **Air:** a quiet, low-passed whoosh over 2.5 m/s.
   - **Reward:** an unlock plays one short note, not an arpeggio. `playRewardTick()` is ready for money ticks. No protocol event calls it yet, and `REWARD` stays silent.
2. **More sounds** is one switch in Settings. It is off by default, and the game saves it. It adds:
   - Boop's voice (the vocal tract), mind cues and state chirps
   - tool cues, the heal arpeggio, slivers, prop pops and the rollback cue
   - the modal synth's sliding and rolling texture, at `CONTACT_TEXTURE_LEVEL` 0.15

   These sounds play through a quieter bus with a 2 kHz low-pass.
3. **The budget against spam:**
   - 6 or fewer one-shot starts in any 1 s window, over all families.
   - The same kind does not start twice in 90 ms. For state chirps, the gap is 0.4 s.
   - When 3, 4 or 5 sounds started in the last second, a new sound must be at least -12, -6 or 0 dB. So room stays free for big hits.
   - The contacts of one snapshot give one sound, sized by the largest. It plays in a microtask after the event loop of the snapshot, with no added delay.
   - A Boop that rests, rolls or slides makes no stream of hits (`ContactSoundTracker`). A prop does not either (`PropContactGate`): it needs a fresh touch at 0.3 m/s or more, or a slam of at least 2.5× its resting impulse.
   - 6 or fewer voices sound at once. When the cap is full, the oldest voice of the lowest priority stops.
4. **Loudness:**
   - `computeHitSizeDb()` compresses speed and impulse into a size in dB. A middle hit (1 N·s at 1.5 m/s) is 0 dB, and small hits go down to -20 dB. A huge hit is +6 dB or less, which is 2× the amplitude of a middle hit.
   - The master chain is: 5 kHz low-pass, then a compressor that catches only stacked hits (threshold -3 dB, ratio 4), then volume × `MASTER_TRIM` 0.85, then a soft ceiling at -4 dBFS. The ceiling is exactly linear up to -8 dBFS.
   - Measured gain for normal signals at 75 %: the old chain was +3.0 dB, because its compressor added make-up gain and its limiter added drive. The new chain is -3.5 dB, which is 6.5 dB lower.
   - Settings now save under `squishy_studio_audio_v2`. An old v1 volume is capped at the 75 % default, so an old save never makes the new mix louder.
5. **No screech:**
   - The old stretch voice is gone. It was a band-pass at Q 7.5 plus a sawtooth through a band-pass at Q 6.
   - Modal band-B modes over 600 Hz have Q ≤ 4 + 3000/f. Frost can triple that value, for the ice chime.
6. **Tactile:** each sound starts at the audio time of its snapshot, and its size follows the measured force.

### 8.2 Measured Before and After

Method: `tests/e2e/sound_sessions.py` records four play sessions from the stand-in physics:

- **A:** 20 s idle.
- **B:** 30 s gentle play: taps, slow drags, a lift and a drop.
- **C:** 30 s violent play: wall throws, a full-charge bowling ball, slaps, the bat and shakes.
- **D:** 30 s of nail and stretch.

`tests/e2e/sound_measure.py --solo` renders each session through the real client sound code in Chromium. It uses an `OfflineAudioContext` at 48 kHz that stops at each 60 Hz tick, with default settings and 75 % volume. `--table before,after,after_extras` prints this table.

| session | mix | events/s (worst 1 s) | voices | LUFS | true peak dBTP | power > 3 kHz dB | share > 3 kHz | power > 1.5 kHz dB | longest tone > 1.5 kHz |
|---|---|---|---|---|---|---|---|---|---|
| A | before | 0 (0) | 0 | silent | silent | — | — | — | 0 ms |
| A | after | 0 (0) | 0 | silent | silent | — | — | — | 0 ms |
| B | before | 5.47 (16) | 7 | -12.9 | -5.4 | -54.5 | 0.011 % | -42.0 | 180 ms |
| B | after | 0.63 (4) | 2 | -28.4 | -5.0 | -67.4 | 0.093 % | -59.8 | 0 ms |
| B | More sounds | 2.90 (6) | 5 | -25.4 | -4.9 | -67.5 | 0.012 % | -57.8 | 185 ms |
| C | before | 30.63 (51) | 12 | -10.6 | -5.1 | -52.1 | 0.011 % | -41.0 | 50 ms |
| C | after | 2.63 (6) | 3 | -26.5 | -4.4 | -57.1 | 0.163 % | -50.7 | 0 ms |
| C | More sounds | 4.00 (6) | 4 | -22.0 | -4.4 | -57.2 | 0.052 % | -50.4 | 100 ms |
| D | before | 4.07 (20) | 7 | -13.6 | -5.4 | -52.9 | 0.025 % | -40.5 | 210 ms |
| D | after | 0.53 (4) | 2 | -32.1 | -5.7 | -69.0 | 0.125 % | -62.1 | 0 ms |
| D | More sounds | 2.37 (5) | 5 | -26.4 | -5.1 | -69.3 | 0.012 % | -59.6 | 145 ms |
| E (400 m/s hits) | after | 2.40 (6) | 4 | -24.0 | -4.5 | -55.7 | 0.236 % | -49.6 | 5 ms |

- **Session E** (room-free branch): 20 s of hits at the 400 m/s safety limit of the play room. Each prop goes into Boop and into the wall, Boop is flung into a wall, a bowling ball is overcharged, and five bowling balls come in one second. The budget holds.
- **Events** are one-shot starts plus modal strikes. A strike within 5 ms of a start counts as part of that sound. **Voices** are SoundSynth voices after the cap.
- **Share above 3 kHz:** the share went up, but the energy went down. In C, the absolute power above 3 kHz fell 5 dB, and above 1.5 kHz it fell 10 dB. The share went up because the loud low drone left the default mix. That drone was the modal rolling texture (-13.8 LUFS in C) and the vocal tract (-10.0 LUFS). So rule 5 is judged on absolute energy and on the longest tone, not on the share. The screech of the old mix sat at 1.5–2.5 kHz, under the 3 kHz line.
- **The suspects in the old mix**, from per-layer solos:
  - **Spam:** prop impacts, with 685 starts in C and a worst second of 30. A resting bowling ball sent its weight every tick. State chirps had 92 starts in B and a worst second of 15, because held and dazed flapped. Each impact also came with a modal strike.
  - **Loudness:** the vocal tract (-10.0 LUFS in C), the modal rolling texture (-13.8) and the state chirps (-15.1 in B).
  - **Screech:** the stretch voice sounded for 22–30 s of each 30 s session, with 21–31 % of its power above 1.5 kHz. The vocal squeak made tones at 1.6–1.7 kHz of up to 565 ms. The state chirps made a 110 ms tone at 2.34 kHz.
- **More sounds** keeps the budget, with a worst second of 6. Boop's voice still makes tonal squeaks of 145–185 ms at 1.8–1.9 kHz, and a state chirp makes a tone of 100 ms at 2.25 kHz. This is why these sounds are off by default.
- **Audio files:** `out/sound/before_violent.wav` and `out/sound/after_violent.wav` are session C, 48 kHz, 16-bit. Git ignores them.
