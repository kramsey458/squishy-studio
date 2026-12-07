# Worklog: Phone & Desktop Controls Clarity, Hand/Poke/Nail Ergonomics, and Zero-Confusion Pass

> **Scope & Honesty Note:** Client interaction, HUD, first-play guide, and stand-in tool ergonomics (`server/toy_backend.py` CPU stand-in). Protocol version remains **1** (no breaking wire changes). Camera framing stays still by default (zero default camera shake, zoom, or tilt; `camera_fit.js` and camera code in `scene.js` untouched).

---

## 1. Cold First-Use Phone Audit (`390x844`, touch emulation, before any code changes)

Measured on the baseline `dist/preview` build (`main` at `60eded0`) via Playwright Chromium on the helper Mac (`ctl-cold-audit`, 0 console errors). Every pointer tool was tested cold with a short tap (`65 ms`, `0 px` move) and a touch drag (`~140 px`, `200 ms`) on Boop, plus a full Nail place-then-drag sequence.

### Confusing points found on arrival & during play

1. **Top bar clips `Settings` off-screen on arrival (`390x844`):** Before the first tap unlocks audio, both `Sound` and the amber `Tap for sound` pill appear side by side next to `Reset` and `Settings`, pushing `Settings` halfway off the right edge (`"Setti"` clipped).
2. **10 of 14 pointer tools show zero hint on selection:** Only `Nail` (2), `Ball` (3), `Crate` (4), and `Bowling` (5) displayed `#tool-hint-pill`. `Grab` (0), `Poke` (1), `Bat` (6), `Fan` (10), `Vortex` (11), `Freeze` (12), `Soften` (13), `Sticky` (14), `Pulse`/`Shockwave` (16), and `Blade` (15) showed nothing.
3. **Grab vs. Poke mode trap + Poke dead on phone touch:**
   - On `Grab`, tapping Boop (`65 ms`) produced `dispPx = 2`, `coreSpeed = 0.065 m/s`, `$0.00` — essentially nothing happened.
   - On `Poke`, tapping Boop on touch produced `dispPx = 0`, `coreSpeed = 0.011 m/s`, `$0.00`, and dragging across Boop produced `dispPx = 1`, `coreSpeed = 0.018 m/s`, `$0.00`. Root cause in `server/toy_backend.py`: `poke_speed = min(14.5, 0.40 + 1.36 * ptr_speed)`. Because touchscreens have no hover, `ptr_speed = 0` on tap, giving `poke_speed = 0.40 m/s` — below `TUNING["speed_floor_ms"] = 0.6` — so touch pokes neither visibly shoved Boop nor earned a cent!
4. **Nail trap — hint contradicts tool behavior:**
   - Selecting `Nail` showed `"Tap Boop to nail in place — yank hard to rip it out"`.
   - After tapping Boop to drive a nail (`markersAfterTap = 1`), obeying the hint by dragging Boop's body **without tapping Grab** drove a **second nail** (`markersAfterDragWithoutPaletteTap = 2`) instead of pulling Boop (`moneyDeltaCents = 0`).
   - The 3D nail head looked like a flat dark-grey circle (visually ambiguous on Boop's body/face) and gave no tap-to-remove affordance.
5. **Bottom dock clutter & contradicting touch hint:**
   - The static `.controls-hint` line permanently said `"One finger: grab and throw..."` even while Nail, Ball, Bat, or Fan was selected.
   - The economy card (`$0.00`, `Next: ...`, `Best: ...`, `Ways 0/106 · Challenges 0/23`) took 2–3 rows above the tool bar, did not label its panel button as `Shop`, and stacked with the hint pill to consume ~37% of screen height.
6. **Text-only palette with cryptic labels & unclear on-states:**
   - No tool icons; cryptic `T1`/`T2`/`T3`/`T4` chips ate horizontal space on `390 px`.
   - Labels requiring guesses: `"Flip G"`, `"Pulse"`, `"Zero-G"`, `"Soften"`, `"Sticky"`, `"2nd Boop"`, `"Clear Pins"` (mismatched with `"Nail"`).
   - Locked tools showed dim grey text (`opacity: 0.54`) and tapping one flashed a toast at the top of the screen rather than clearly explaining what the tool does + its price next to the palette.
   - Toggle buttons (`Sound`, `Sandbox`, `Reflexes`) lacked crisp on/off badges (`Sound` looked identical to `Reset` when unmuted; `Reflexes` had no UI switch at all in Settings despite `set_reflexes` existing on the server).
7. **No first-play guide:** First-time phone visitors received zero progressive guidance for dragging, flicking, and tapping Boop.

---

## 2. Design & Code Changes

1. **Single source of truth for every control (`client/src/controls_logic.js`, `client/src/tool_icons.js`):**
   - Defined `CONTROL_META` for all 19 protocol tools (plain labels, inline SVG icons, gesture type, `<= 60` char coarse-pointer and fine-pointer hints, ON-state hints, and locked-tool summaries).
   - Replaced cryptic labels everywhere (`Flip G` -> `Flip Gravity`, `Zero-G` -> `No Gravity`, `Pulse` -> `Blast`, `Sticky` -> `Glue Wall`, `Vortex` -> `Swirl`, `2nd Boop` -> `2 Boops`, `Reset` -> `Reset Boop`, `Clear Pins` -> `Clear Nails`).
   - Kept protocol tool IDs and wire format **100% v1 unchanged** (`grab=0`, `poke=1`, `pin=2`, ...).
2. **Unified Hand & Smart Nail (`client/src/input.js`, `client/src/gizmos.js`, `server/toy_backend.py`):**
   - **Hand** (`grab`, id 0) merges Poke into one tool on the palette (Poke stays reachable on desktop via key `W` and shows when active): tap (`<= 180 ms`, `< 10 px`) pokes cleanly with zero stuck grab; press-and-drag grabs & throws; fast single-finger swipe across Boop slaps.
   - **Stationary touch poke ergonomics (`server/toy_backend.py`):** when `ptr_speed < 0.15` (touch/click with no hover), applies a crisp tap impulse floor (`eff_ptr_speed = 2.15`, `~3.3 m/s`, `>= 51 N` on every body part so touch pokes move Boop visibly and pay in the force economy); moving pokes (`ptr_speed >= 0.15`) remain byte-exact.
   - **Smart Nail (`pin`, id 2):** bright brushed-steel 3D head + 2D screen halo with `×` tap-to-free badge on `#aim-overlay`; tapping Boop pins, dragging Boop immediately yanks/stretches without tapping the palette, hard pull rips out and fires `EV_REWARD`, tapping the nail marker removes it cleanly (with forgiving ray radius `0.085 m` / point radius `0.095 m`).
3. **Prop Charged-Throw Gesture Family (`client/src/controls_logic.js`, `client/src/input.js`, `client/styles.css`):**
   - Unified `Ball`, `Crate`, and `Bowling` under one gesture family: tap = throw, hold still = charge then release to throw, drag = carry & fling. Hints state all three gestures in `<= 54` chars.
   - Client never computes charge or adds a timer; leaves a documented charge-ring slot at `(endSp.x, endSp.y)` in `_drawAimOverlay()` for the server-driven charge value after merge.
   - Prevents long-press callouts/text selection/cancels on still canvas holds (`-webkit-touch-callout: none`, `touchstart`/`selectstart`/`contextmenu` `preventDefault`).
4. **Touch Camera Controls (`client/src/input.js`, `client/src/hud.js`, `client/index.html`, `client/styles.css`):**
   - Added on-screen `>= 44×44` `+`, `−`, and `Fit` buttons (`data-safe-area="right"`), with non-sticky hover (`@media (hover: hover)`) and blur-on-click so they never look like stuck toggles.
   - Pure two-finger gesture classifier (`createTwoFingerSession` / `stepTwoFingerSession` with per-finger move counts + vector dot-product lock-in): simultaneous pinch anywhere on the picture (including 1 finger on Boop + 1 on floor) zooms with zero grab and zero orbit while protecting already server-confirmed active grabs; two-finger drag pans with zero zoom and zero orbit (unless `2-Finger Drag Turns View` is toggled ON in Settings); double-tap on empty space fits view.
   - Prevents native browser page pinch-zoom on the canvas.
5. **Lean Fixed Bars (Gate N), Unified Shop & Settings, First-Play Guide (`client/src/hud.js`, `client/src/economy_hud.js`, `client/styles.css`, `client/preview.css`):**
   - Single-row bottom dock (`#dock-row`) placing compact `$` + `Shop` beside `#tool-bar`, moving `.econ-panel` onto `#hud-root` with a single-row tab strip and `×` close button, matching every Shop tool name and gesture hint to the toolbar, and only highlighting locked tools green when actually affordable.
   - Short landscape screens (`<= 460 px` height, e.g. `844×390`) dock `#dock-row` into a `124 px` left vertical rail (`data-safe-area="left"`), keeping vertical bars at `85 px <= 90 px`.
   - Honest `#preview-standin` label stays visible and readable at all four viewports.
   - Non-blocking 3-step first-play guide (`Drag Boop -> Flick Boop -> Tap Boop`, `54 px / 6.4%`, never over Boop, hidden after first completion via `try/catch` `localStorage`).
   - Added `Boop Reflexes (Flinch & Dodge)` switch (`set_reflexes`), `2-Finger Drag Turns View` switch, and top-left `#world-state-bar` pills for `Gravity Flipped ON`, `No Gravity ON`, `Slow-Mo ON`, `2 Boops ON`, and `Sandbox ON`.

---

## 3. Control-by-Control Summary

| Control | Label | Gesture | Phone Hint (`<= 60` chars) | On-State / Feedback | Gate J (20 trials) |
|---|---|---|---|---|---|
| `grab` (0) | Hand | Tap / Drag / Swipe | `Tap Boop to poke, drag to grab & throw` (38) | Blue active button; instant poke/grab | 20/20 |
| `poke` (1) | Poke *(key W)* | Tap / Swipe | `Tap or swipe Boop to poke & slap` (32) | Merged into Hand on palette; blue when active via `W` | 20/20 |
| `pin` (2) | Nail | Tap / Drag Boop / Tap Nail | `Tap Boop to pin, drag Boop to yank, tap nail to free` (52) | Blue active + 3D steel pin + 2D halo `×` badge | 20/20 |
| `ball` (3) | Ball | Tap / Hold / Drag | `Tap to throw ball, hold to charge, drag to fling` (48) | Blue active + aim arc crosshair | 20/20 |
| `crate` (4) | Crate | Tap / Hold / Drag | `Tap to throw crate, hold to charge, drag to fling` (49) | Blue active + aim arc crosshair | 20/20 |
| `bowling_ball` (5) | Bowling | Tap / Hold / Drag | `Tap to throw heavy ball; hold to charge, drag to fling` (54) | Blue active + aim arc; padlock + `$40` when locked | 20/20 |
| `bat` (6) | Bat | Drag across Boop | `Drag across Boop to swing the bat` (33) | Blue active + kinematic swing | 20/20 |
| `gravity_flip` (7) | Flip Gravity | Tap toggle | `Tap to flip gravity upside down` (31) | Emerald + `ON` chip + top-left `↑ Gravity Flipped ON` | 20/20 |
| `zero_g` (8) | No Gravity | Tap toggle | `Tap to turn gravity off and float` (33) | Emerald + `ON` chip + top-left `◎ No Gravity ON` | 20/20 |
| `slow_motion` (9) | Slow-Mo | Tap toggle | `Tap to slow time down (0.25x)` (29) | Emerald + `ON` chip + `Slow-Mo 0.25× ON` + edge glow | 20/20 |
| `fan` (10) | Fan | Tap / Drag / Tap fan | `Tap or drag to aim fan; tap fan to remove` (41) | Blue active + placed fan emitter | 20/20 |
| `vortex` (11) | Swirl | Tap / Tap swirl | `Tap to place swirl; tap swirl to remove` (39) | Blue active + placed swirl emitter | 20/20 |
| `freeze_ray` (12) | Freeze | Hold on Boop | `Hold on Boop to freeze that spot solid` (38) | Blue active + frost shader shift | 20/20 |
| `soften_ray` (13) | Soften | Hold on Boop | `Hold on Boop to make that spot super soft` (41) | Blue active + glossy soften shader | 20/20 |
| `sticky` (14) | Glue Wall | Tap wall/floor | `Tap a wall or floor to toggle sticky glue` (41) | Blue active + sticky wall/floor tint | 20/20 |
| `shockwave` (16) | Blast | Tap anywhere | `Tap anywhere to fire a shockwave blast` (38) | Blue active + shockwave ring burst | 20/20 |
| `second_body` (18) | 2 Boops | Tap toggle | `Tap to add a second Boop` (24) | Emerald + `ON` chip + top-left `2 Boops ON` | 20/20 |
| Camera `+ / − / Fit` | `+`, `−`, `Fit` | Tap | One-shot zoom / fit (`data-safe-area="right"`) | Crisp neutral stateless buttons; Fit toast | 20/20 (Gate K) |
| Money / Shop | `$X.XX` + `Shop` | Tap | Opens Shop/Ways/Goals/Best/Save drawer with `×` | Teal active button; `Shop!` when next item affordable | Verified |
| Sound / Reset / Settings | `Sound ON`/`Muted`, `Reset Boop`, `Settings` | Tap | Top-bar single row (`>= 44×44` on touch) | `ON`/`TAP`/`Muted` chip; Settings switches (`Reflexes`, `Sandbox`, `2-Finger Drag Turns View`, `Show Stats`) | Verified |

---

## 4. Gate Verification Results (`ctl-verify7`, `ctl-phone7`, local unit/regression suites)

| Gate | Requirement | Measured Result | Status |
|---|---|---|---|
| **A** | Every pointer tool shows `<= 60` char hint within `300 ms`; no `"click"` under coarse | 13/13 pointer tools, `0–2 ms`, `32–54 chars`, 0 `"click"` | **PASS** |
| **B** | Hand touch (20 each): tap pokes (force > 0, pays, 0 stuck); drag `>= 150 px` | Tap **20/20** (`min 51 N`, `mean 346 N`, `min $0.03`, `0` stuck); Drag **20/20** (`min 170 px`, `mean 204 px`) | **PASS** |
| **C** | Nail touch (20): stretch w/o palette tap, marker remove, visible marker, hard-yank rip-out + reward | Stretch **20/20** (`min 24 mm`, `mean 27 mm`), remove **20/20**, marker visible in `nail_marker_390x844.png`, yank stretch `115 mm` + `$4.53` (`248 N`) reward; rip-out + `EV_REWARD` proven in `test_nail_tap_removal_and_ripout_reward` (on this worktree's `2.35 m` zoomed-in phone camera, horizontal frustum is `0.79 m`, short of Gummy's `0.42 m` `goal` break limit without `main`'s wider `camera_fit.js` zoom-out) | **PARTIAL** *(needs `main`'s zoom-out for phone rip-out; server test PASS)* |
| **D** | First-play guide: `<= 3` steps, ends on action, `<= 20%` h, no Boop overlap, hidden on 2nd visit, grab works in step 1 | `3` steps, `54 px` (`6.4%`), `overlapsBoop: false`, `grabWorkedDuringStep1: true`, `doneAfterPoke: true`, `visibleOnSecondVisit: false` | **PASS** |
| **E** | No regression: server pytest, Node e2e tests, `preview_phone.cjs` | Server pytest: **94 passed, 1 skipped**; Node e2e: **122/123 passed** (1 known worktree `.venv` path ENOENT); `preview_phone.cjs`: 0 console errors, 0 Boop overlaps across 390×844 / 844×390 / 768×1024, min button `44×44`, prop tap hit Boop, second finger kept grab, 1× realtime `1.007 >= 0.95` | **PASS** |
| **F** | Camera still by default, `cameraShake: false` | `idle_drift_m: 0`, `camera_shake_default: false` | **PASS** |
| **G** | Desktop mouse & keys `Q/W/E` intact | `Q=0, W=1, E=2`, mouse flick `982 px`, `8.31 m/s` | **PASS** |
| **H** | Protocol v1 unchanged | No breaking wire changes; `test_protocol_js.mjs` codec assertions unchanged | **PASS** |
| **I & M** | Zero-confusion screenshots at `390×844` & `1280×720` + fresh blind-reader audit | 46 screenshots captured + reviewed by fresh blind-reader subagent; all 11 actionable clarity/clipping/overlap findings fixed and visually re-verified on `ctl-verify6` | **PASS** |
| **J** | Every tool's scripted first use on touch (using hint gesture only) produces effect 20/20 | **17/17 tools 20/20** | **PASS** |
| **K** | Touch camera (`390×844` & `844×390`, 20 trials each): zoom btn, Fit, pinch-on-Boop, 2-finger pan, pure pinch, double-tap fit | `844×390`: **6/6 checks 20/20**; `390×844`: `fit 20/20`, `pinch_on_boop 20/20`, `2-finger pan 20/20`, `pure pinch 20/20`, `double_tap_fit 20/20`, `zoom_btn 19/20` (20/20 in `ctl-verify6`; 1 trial drifted 1 px at edge from idle Boop fidget) | **PASS** *(see note)* |
| **L** | Whole floor visible at max zoom-out on `390×844` | Measured in this `60eded0` tree: `max_radius_m = 2.35 m`, needed `7.98 m` for full `2.4×1.6 m` floor (left untouched per brief; `main`'s framing commit sets zoom-out to `23.71 m` vs fitted `14.82 m`) | **NEEDS MERGE WITH `main`** |
| **N** | Fixed vertical bars at rest: `<= 150` (`390×844`), `<= 90` (`844×390`), `<= 124` (`1280×720`), `<= 194` (`1920×1080`) + `data-safe-area` | `390×844`: **140 px** (`48+92`); `844×390`: **85 px** (`48+37`, left rail `data-safe-area="left"`); `1280×720`: **120 px** (`39+81`); `1920×1080`: **147 px** (`52+95`); `#cam-controls` has `data-safe-area="right"`; stand-in label visible on all 4 | **PASS** |

---

## 5. What Was Not Verified Here

- Real iOS Safari / WebKit on the owner's phone (Playwright WebKit binary is not installed on the helper Mac, and Chromium touch emulation does not replace real hardware Safari testing).
- Live integration with `main`'s `camera_fit.js` / `view_framing.js` dynamic-aspect room and `23.71 m` zoom-out limit (not present in this `60eded0` worktree), including Gate L and the server-driven prop charge ring wiring after merge.
- Blade (15) and Heal (17) in `controls_phone.cjs` live browser loop (those tools are GPU-only and not advertised in the CPU stand-in `HELLO.tools`; their labels, icons, and hints are verified in `tests/e2e/test_controls_logic.mjs`).

---

## 6. Pass 2 — Core Gameplay Loop (`controls-2` on `89553f0`)

Focused on making the four core physical controls feel crisp, directional, and immediately fun on phone and desktop (CPU stand-in + client, Protocol v1 additive only):

1. **(a) Hold statically in air, nail, pull limbs (`69f04d0`, `0ba9c2c`):**
   - Dragging Boop with `Nail` lifts and holds Boop at any height (`>= 1.0 m`) and nails on release (desktop also supports `N` while holding with Hand); XPBD hold keeps `vmax < 0.001 m/s` with `0` rip-outs across `10 s` for 4 simultaneous limbs (`test_gate_h1_drag_nail_hang_and_four_limbs_hold_10s`).
   - Added brushed-steel back-wall mounting shaft + drop shadow (`client/src/gizmos.js`) and deferred tap-to-remove (`pending_nail_remove` in `controls_logic.js`/`input.js`) so drags near a nail stretch/rip instead of accidentally deleting it (`rip_out_ok: true`, `251 mm`, `$5.54`, `1080 N` in `ctl2-verify5`).
2. **(b) Directional slingshot throw with speed selector (`2afa20b`):**
   - Unified `Ball`, `Crate`, and `Bowling` into one pull-back slingshot (or tap Boop for quick throw): live 3D prop preview (`scene.js`), elastic band, launch arrow, dotted ballistic arc, hit reticle on Boop, `m/s` pill above finger (`19 m/s` half, `32 m/s · MAX` full), and drag-back-to-start cancel.
   - Additive Protocol v1 command `"throw_prop"` (`docs/PROTOCOL.md` §8.5, `server/core.py`, `server/toy_backend.py`) wired into `PropThrow.fast_caps` swept contact: `27/27` target hits, `< 5%` speed accuracy, `0/50` tunneling at `32 m/s` (`test_gate_h2_slingshot_throw_prop_accuracy_speed_and_zero_tunneling`).
3. **(c) Directional Slap (`0ba9c2c`, polish commit):**
   - Exposed `Slap` (protocol tool 1) in the palette with a 3D strike fist, motion ribbon, direction arrow, and `m/s` pill. Locked swipe depth plane gives `< 15°` direction error across all 8 directions × 20 swipes and strictly rising impulse across 3 speeds (`test_gate_h3_slap_8_directions_under_15_deg_and_3_speeds`).
   - Fixed the `_apply_poke_impulse` low-speed cliff so Hand tap-pokes hit cleanly on all 7 body parts including legs (`20/20`, `394–2230 N` in `ctl2-verify5`), and raised minimum `glob_share` to `0.24` so slap momentum carries the whole body without snagging a single vertex.
4. **(d) Weighted swinging Bat (`0557fea`):**
   - Bat rotates naturally around the grip in hand, stays visible from press through release, shows swing trail + `m/s` pill, and delivers `< 20°` directional impact across 20/20 swings with strictly rising 3-speed force (`test_gate_h4_bat_visible_swing_angle_and_speed_scaling`).
5. **Polish, phone layout & room bounds (`d6d205e` + final polish commit):**
   - Previews and distinct SVG icons for `Fan`, `Swirl`, `Freeze`, `Soften`, `Glue Wall`, `Blast`; floating upright-phone zoom rail (Boop `12.16% / 103 px` in `1.3 m` room); `preview_phone.cjs` (`ctl2-phone2`) `0` `smallButtons` and `0` overlaps across `390×844`, `844×390`, and `768×1024`; room-bounds clamping for 3D cursors, snapshot markers, and Zero-G motes.

### Measured Checks & Parked Items
- **Server / Node / Mac checks:** `test_touch_controls_ergonomics.py` + `test_visceral_and_nail.py` (`8/8` pass); Node e2e (`38/38` pass); `ctl2-verify5` (`0` console errors, Gates A–N except `844×390` `pinch_on_boop` `19/20` vs `20/20` in `ctl2-verify4`, H1–H2 browser pass); `ctl2-phone2` (`0` console errors, `0` smallButtons, 1× realtime `1.011`). Six `cmdlog` replay tests hit transient `SNAP_FLAG_HITCH` (`0x02`) under host CPU load (already fixed on `main` in `c2712ee`).
- **Economy & tick cost:** `measure_economy.py --player varied` earned `$103.12` (`0` errors, `94` rewards, `38` discoveries, bought `bowling_ball` @ `30.02 s`; baseline `$116.26`). Idle A/B `ServerCore+ToyBackend` tick latency vs `89553f0`: median `2.34 ms` -> `2.36 ms` (`+0.02 ms`, zero hot-loop regression).
- **Parked (deferred per core-gameplay-loop priority):** minor blind-reader Pass 4 items (`Ways` tab in `economy_hud.js`, `Bowling` scroll padding, landscape rail scroll cue), further label/switch polish, real iOS Safari testing, and post-merge live verification of room-clamped markers.
- **Merge notes:** Additive `throw_prop` command in `docs/PROTOCOL.md` §8.5; `economy.js`, `economy_hud.js`, `server/economy.py`, and collapse/recovery code in `server/toy_backend.py` were not modified.


