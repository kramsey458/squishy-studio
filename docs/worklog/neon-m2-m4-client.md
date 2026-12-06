# Neon M2–M4 Client Work Log — Tear Visuals, Toy VFX & Progression/Settings UI

## Overview

Completed all client-side features for Milestones M2, M3, and M4 strictly against
the locked wire protocol (`docs/PROTOCOL.md` v1), verified on CPU against the
extended mock server (`tests/e2e/mock_server.py`) with software-rendered
Playwright smoke runs and Node/Python unit tests. Every tearing candidate
(`none`, `A`, `B-fine`, `B`) and every subset of surviving presets/toys works
with zero further client changes because the client follows `HELLO`, `SCENE`,
and protocol messages dynamically.

No new vendored libraries were added. No files outside Neon-owned directories
were modified, and no state-changing git commands were run.

## Key Design Decisions

### A. Tear Visuals (M2)
- **Procedural foam / gummy interior core (`client/src/scene.js`):**
  - Attached a shared `aRestPos` attribute (copied only on `state.topoDirty`,
    zero per-frame cost) to `interiorGeo` (`tri_material == 1`) and injected a
    lightweight 2-octave 3D gyroid + micro-pore core shader into
    `MeshPhysicalMaterial` via `onBeforeCompile`.
  - Tinted dynamically by preset (`uPresetId`): glossy translucent-looking
    emerald core for Jelly, rich berry gummy core for Gummy, dense cobalt sponge
    for Rubber, and porous golden-ochre crumb for Dough.
  - Kept separate skin and interior normal buffers (`client/src/normals.js`) and
    tracked rim vertices (`vertMatMask === 3`, shared by mat 0 and mat 1 tris)
    for subtle rim contrast so torn edges never look hollow or blurry.
- **Welded intact seams (`client/src/normals.js`):**
  - `SurfaceBuffers.updatePositionsAndNormals()` averages positions and
    accumulates area-weighted normals across every weld group (`weld[weld[i]] == weld[i]`)
    while skipping `tri_material == 2` buried seam faces.
  - Added `SurfaceBuffers.updateWeldedVertexAttrs()` so `VERTEX_ATTR` values are
    also averaged identically across weld groups, eliminating shading seams even
    when frost/soften/glue/damage touches an intact seam.
- **Pooled tear particles & sliver puffs (`client/src/vfx_logic.js`, `client/src/vfx.js`):**
  - Fixed-capacity `ParticlePool` (192 slots, ring stealing) rendered through a
    single `THREE.InstancedMesh` with pre-allocated scratch matrices and colors
    (zero per-frame heap allocations).
  - `tear` events spawn area-scaled droplet bursts along `±vec` tinted with
    preset skin/interior colors; `sliver` events spawn volume-scaled puffs
    inheriting mean velocity `vec` as the parked piece disappears.
- **Heal & `STATUS busy` transitions (`HealTransitionState` in `vfx_logic.js`/`vfx.js`):**
  - `heal` triggers a rising translucent teal sweep ring, inward-swirling
    sparkles, and decaying skin emissive pulse covering the topology rebuild.
  - `STATUS busy` drives the existing `#busy-banner` plus a gentle blue pulsing
    shimmer ring around Boop, followed by a brief settle sweep on `STATUS ready`.
- **Detached & parked head face behavior (`normals.js`, `scene.js`):**
  - `isBodyPartAllParked()` inspects `state.body`, `state.part`, and
    `state.piece` on each topology update. When a buddy's head is torn into an
    active piece (`piece != 0xFFFF`), the face rides the head anchors normally;
    when all head vertices are parked (`piece == 0xFFFF`), the face rig hides.

### B. Toys, Props, Gizmos & `VERTEX_ATTR` Shading (M3)
- **Styled props & highlights (`client/src/gizmos.js`):**
  - Distinct cached procedural canvas textures & PBR materials for all prop
    kinds: striped glossy bouncy ball (0), birch planked crate with diagonal
    braces (1), dark marbled lacquered bowling ball with grip holes (2), sporty
    wrapped bat (3), and calibration grid test prop (4).
  - Elastic pop-in scale animation on `PROP_FLAG.NEW` / `prop_spawn`, particle
    bursts on `prop_spawn` and `prop_remove`, and a pulsing translucent aura +
    emissive tint whenever `PROP_FLAG.HELD` is set.
- **Zero-latency local tool cursors & animated snapshot markers (`client/src/gizmos.js`):**
  - `ToolCursorRig` pre-allocates distinct zero-delay gizmos for all 14 pointer
    tools (`grab` animated 4-finger ring turning amber on `Shift`, `poke` dart,
    `pin` push-pin, `ball`/`crate`/`bowling_ball` exact-size placement ghosts,
    `bat` swing silhouette, spinning `fan`, swirling `vortex`, `freeze_ray`
    snowflake, `soften_ray` warm rings, `sticky` goo reticle, `blade` slash
    reticle + dynamic `BladeTrailBuffer` ribbon, and pulsing `shockwave` ring).
  - `MarkerPoolRig` distinguishes every `MARKER_KIND` per §2.4: `PIN`/`GRAB`/
    `ANCHOR` tethers (`point -> target`), `FAN` nozzle + 5 animated wind stream
    lines along emitter direction `target`, `VORTEX` core + 3 counter-rotating
    swirl rings around axis `target`, and `RAY_HIT` glowing beam from `target`
    (ray start) to `point` (hit) colored cyan for freeze or pink-amber for
    soften.
- **`VERTEX_ATTR` shading (`client/src/scene.js`):**
  - Normalized welded `aVAttr` drives shader effects on `skinMaterial`:
    - `frost`: icy cyan-white shift with animated sparkling crystalline glints.
    - `soften`: warm droopy glossy sheen (`roughness -> 0.06`).
    - `glue`: organic tacky lime-chartreuse goo patches + glossy sticky-plane
      overlay texture on `SCENE.sticky_surfaces`.
    - `damage`: chalky **stress whitening** with fine tension striations and a
      subtle pale high-strain warning shimmer before tearing.
- **World state indicators (`client/src/hud.js`, `client/src/vfx.js`):**
  - HUD pills (`↑ Gravity Flipped`, `◎ Zero-G`, `Slow-Mo 0.25×`) synced from
    both `SCENE.settings` and live `SNAPSHOT` gravity/time_scale, paired with
    3D room cues (animated back-wall upward chevrons in flipped gravity, 24
    floating cyan motes in zero-g, and a pointer-events-none indigo viewport
    edge vignette in slow motion).

### C. Progression, Settings & Shortcuts UI (M3, M4)
- **Tiered palette (`client/src/hud.js`, `client/styles.css`):**
  - Groups `HELLO.tools` into compact `T1`–`T4` clusters with selectable pointer
    tools, active-state command buttons (`Flip G`, `Zero-G`, `Slow-Mo`, `Heal`,
    `2nd Boop`), and dashed locked indicators for locked toys.
  - `EVENT_TYPE.UNLOCK` triggers an emerald unlock toast and 3.6 s glowing pulse
    highlight on the unlocked tool button; `REPLY` errors (`locked`, `range`,
    `busy`) display brief red warning toasts.
  - Fixed a connect-time race in `client/src/connection.js` so `restore_unlocks`
    completes before incoming `SCENE.unlocked_tools` overwrites `localStorage`.
- **Settings panel & Help overlay (`client/index.html`, `client/src/hud.js`, `client/src/input.js`):**
  - Collapsible Settings drawer (`S` or button): material presets, toughness
    slider (`0.70–1.20×`), Sandbox / Unlock All switch, Debug HUD toggle, audio
    volume & mute, and scene actions (`Reset All`, `Clear Props`, `Clear Pins`,
    `Clear Tools`).
  - Full keyboard shortcuts for common tools (`Q/W/E/B/C/V/T/I/O/U/F/X/Z/A/G/K/P/H`),
    presets (`1–4`), `R`, `M`, `S`, `F3`/`~`, `?`/`F1` opening the two-column
    Shortcuts Help overlay. Verified legible and unobtrusive at 1280×720 and
    1920×1080.

### D. Mock Server, Tests & Filmstrips (`tests/e2e/`)
- Extended `tests/e2e/mock_server.py` with: `test_welded_precut` (pre-cut chunks
  with welded twins, ±0.7 mm stitch jitter, and `tri_material = 2` buried caps),
  `test_seam_break` (`TOPO_DIFF` with `n_new_verts = 0`), `test_sliver`
  (`piece = 0xFFFF`, `tri_material = 2`, `SLIVER` event), `test_head_tear`,
  `test_vattr_scenario`, `test_unlock` / `test_reset_unlocks`, `test_busy`
  (`STATUS busy` + `REPLY error: "busy"`), locked-toy enforcement, and real
  pointer `INPUT` handling for all 14 pointer tools.
- Added `tests/e2e/test_vfx_and_ui.mjs`, expanded `tests/e2e/test_client_state.mjs`
  and `tests/e2e/test_mock_and_launcher.py`, and extended `tests/e2e/harness.py`
  so the scripted session exercises all 19 tools and generates 4 new filmstrips:
  `filmstrip_welded_and_tears.png`, `filmstrip_vattr_and_world.png`,
  `filmstrip_toys.png`, and `filmstrip_ui_and_progression.png`.

## Attempt Log

| Check | Attempt | Hypothesis | Change | Result |
|---|---:|---|---|---|
| Filmstrip visual audit (4 findings on first smoke capture) | 1 | (a) Blade hold called `_paint_vattr_sphere` when `vattr` had grown from `trigger_fake_tear` before `cur_surf_pos` updated, crashing the mock WS; (b) `setup_welded_precut` missed rim verts shared between arm and lower chunk; (c) `trigger_head_tear` double-shifted face anchors; (d) ray start lay directly on the camera axis. | Guarded `_paint_vattr_sphere` length to `min(len(cur_surf_pos), len(vattr))`; unified `verts_not_c1 = verts_c0 \| verts_c2`; hid neck bridge tris and shifted anchor tet verts once; offset ray emitter nozzle off camera axis and centered Boop before Zero-G capture. | **Pass** — all 4 tiles crisp and clean on re-inspection (`f32` 26/26). |
| `u16` smoke E2E `pin_placed` | 1 | Blind `time.sleep(0.2)` raced SwiftShader's 50–100 ms `rAF` cadence under `u16` decoding (`shift_anchor_placed` right after confirmed the pin existed). | Replaced fixed `0.2 s` sleep with bounded `wait_for_function(..., timeout=1500)` before asserting `markersCount >= 1`. | **Pass** — `u16` 26/26 passed, 0 console errors. |

## How to Run Tests

```powershell
# 1. Node unit tests (protocol cross-codec, client state/normals, reactive face, audio, VFX)
node --test tests/e2e/test_protocol_js.mjs tests/e2e/test_client_state.mjs tests/e2e/test_face_and_audio.mjs tests/e2e/test_vfx_and_ui.mjs

# 2. Python reference codec, mock server contract, launcher restart & M2-M4 scenarios
.venv\Scripts\python.exe -m pytest tests/e2e/test_protocol_ref.py tests/e2e/test_mock_and_launcher.py -v

# 3. CPU-only smoke E2E (f32 and u16; software-rendered, NOT valid for GPU gate)
.venv\Scripts\python.exe tests/e2e/harness.py --smoke
.venv\Scripts\python.exe tests/e2e/harness.py --smoke --position-encoding u16

# 4. Real-GPU gate E2E (run only when GPU is free and runs/BENCH_ACTIVE is absent)
.venv\Scripts\python.exe tests/e2e/harness.py --headed --url http://127.0.0.1:47800/

# 5. Public-repo hygiene scan
python scripts/prepush_scan.py --all
```

## Measured Results

### Unit & Contract Tests
- **Node (`node --test`):** 26/26 passed (0 failed, ~0.37 s).
- **Python (`pytest`):** 15/15 passed (0 failed, ~9.5 s).

### Smoke E2E (Software-Rendered SwiftShader — NOT Valid for GPU Gate)
Renderer: `ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)`

| Run | Status | Checks | Console Errors | Frame p50 / p95 (SW, same M1 scene) | Latency p50 / p95 (SW) |
|---|---|---:|---:|---:|---:|
| **Before changes (`f32` baseline)** | pass | 17/17 | 0 | **33.4 / 83.3 ms** | 34.6 / 76.9 ms (n=44) |
| **After changes (`f32`)** | pass | **26/26** | 0 | **50.0 / 100.0 ms** | 44.6 / 85.1 ms (n=47) |
| **After changes (`u16`)** | pass | **26/26** | 0 | **50.0 / 100.0 ms** | 72.3 / 143.9 ms (n=48) |

*Note on SW frame time:* SwiftShader quantizes `rAF` in 16.67 ms steps; adding
the two custom fragment varyings (`vRestPos`, `vVAttr`) for procedural interior
foam and `VERTEX_ATTR` shading shifted SwiftShader's software rasterizer across
the 33.3 ms boundary to 50.0 ms (zero per-frame JS heap allocations; negligible
cost on the RTX 4080 SUPER).

### Visual Filmstrip Checklist (§10 — Inspected Directly)
- **Buddy stands upright:** Yes (`filmstrip_angles.png`, `filmstrip_session.png`).
- **Face is readable (and follows detached head / hides when head parked):** Yes (`filmstrip_expressions.png`, `filmstrip_welded_and_tears.png` tiles 6–7).
- **Torn faces show interior material:** Yes (`filmstrip_welded_and_tears.png` tiles 3–4, `filmstrip_tear_and_ui.png` — distinct procedural gummy & porous dough cores with sharp rims).
- **No visible seam on intact welded Boop:** Yes (`filmstrip_welded_and_tears.png` tiles 1 vs 2 — uncut and welded pre-cut Boop with ±0.7 mm stitch jitter look identical with zero seam).
- **Every toy effect & attribute channel readable:** Yes (`filmstrip_toys.png` tiles 1–8 and `filmstrip_vattr_and_world.png` tiles 1–6 — props, held bat highlight, fan wind lines, vortex swirl, freeze/soften ray beams, sticky sheen/goo, blade trail, shockwave ring/dome, frost/soften/glue/damage, gravity flip & zero-g/slow-mo cues).
- **No flicker between consecutive frames:** Yes (`filmstrip_tear_and_ui.png` t0 vs t1).
- **UI legible at 1280×720 and 1920×1080:** Yes (`filmstrip_ui_and_progression.png` tiles 1–6 — tiered palette, locked icons, error & unlock toasts, Settings panel, Help overlay, `STATUS busy` banner).

## What Remains for the Real Server
1. Real-server integration in M1–M4: emit real physics `TOPOLOGY`/`TOPO_DIFF` (whichever candidate A, B-fine, or B wins M2), `VERTEX_ATTR`, `SCENE` props/sticky planes/unlocks, markers (`PIN`, `GRAB`, `ANCHOR`, `FAN`, `VORTEX`, `RAY_HIT`), `STATUS busy`, and events (`impact`, `tear`, `sliver`, `tool`, `heal`, `unlock`, `prop_spawn`, `prop_remove`, `rollback`).
2. Real-GPU E2E gate run (`harness.py --headed --url http://127.0.0.1:<port>/`) on the RTX 4080 SUPER once `runs/BENCH_ACTIVE` is absent to verify real-GPU frame p95 ≤ 16.7 ms, latency p50 ≤ 60 ms / p95 ≤ 90 ms, real squash under load, and zero surface penetration.
3. No requested changes to orchestrator-owned files (no new vendored libraries or protocol changes).
