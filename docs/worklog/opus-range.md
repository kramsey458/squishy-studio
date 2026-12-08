# Work log: The Range (launch for distance)

Agent: opus (implementation sub-agent of the orchestrator). Dates: 2026-12-06 and 2026-12-07.
Branch `range` (base cf13623). CPU only on this PC. Browser runs on the M6 helper
(`scripts/mac_job.py`, jobs `range-*`).

The owner's words: "lets try a steady side scroll that is smooth and moves as
boop travels in the world/level. i also want to add an experimental first
person/third person mode where you can fly through the world/objects you
created from boops pov or from behind boops back pov. speed int he real
solver? i want this to be fun and realistic".

## 1. What was built

| File | Content |
|---|---|
| `server/range_world.py` | new: the Range. Open right wall and ceiling past the room, the floor at any x, the real air on the outline, the flight pose (hold = spread, release = tuck), the righting reflex, the fan and the bouncer, the run (phases, tally, bests), the commands, HELLO and SCENE parts, event 13. |
| `server/toy_backend.py` | hooks only. With the Range off, the solver is bit-identical to the base (test). |
| `server/protocol.py`, `client/src/protocol.js` | `EV_RANGE = 13`. |
| `client/src/range_camera.js` | new, pure: the side scroll camera and the experimental chase camera. |
| `client/src/range_view.js` | new: the range in three.js (moving ground, marks, signposts, horizon, far hills, the objects). |
| `client/src/range_mode.js` | new: the mode (buttons, hold, readout, tally card, build bar, Settings group, hook `window.__squishyRange`). |
| `client/src/scene.js`, `client/src/main.js` | two small hooks: `scene.cameraOverride` and `rangeMode.update(now)`. |
| `tests/server/test_range.py` | 13 tests (bit-identical room, limits, run record, objects, pose, fan, landing at 40 m/s). |
| `tests/server/measure_range.py` | the gate measures G2, G3, G4, G7 and the far precision check. Output `out/range_measure.json`. |
| `tests/e2e/test_range_camera.mjs` | G5 and G6 by construction, with no WebGL. |
| `tests/tools_mac/jobs/range_run.cjs` | the browser job: G1, G5, G6, G8, the two videos. |
| `docs/PROTOCOL.md` §9, `docs/GAME.md` §9 | the wire changes and the mode with its upgrade ideas. |

Not changed: `server/economy.py`, `client/src/economy.js`,
`client/src/economy_hud.js`, `client/src/input.js`, `client/webgpu.html`,
`client/src/webgpu/`.

## 2. Design

The loop:

1. The player presses "The Range ›". The right wall of the room opens onto a
   range with no end (objects up to 2 km). Marks every metre, a number every
   5 m, signposts at 10, 25, 50, 100, 250 and 500 m. The horizon and the far hills stay fixed.
2. The player throws Boop with any launcher of the room. The run starts when
   Boop's centre passes the open wall (x = 1.2 m).
3. In the air, one finger held = spread (more area, more drag, a little lift,
   the fan lifts Boop). Released = tuck (a ball: less drag, a softer landing).
   Space does the same on a desktop.
4. The run ends when Boop rests (under 0.3 m/s for 0.6 s on the floor) or after
   60 s. The tally card shows distance, height, top speed, air time, bounces and
   peak force, each with its best. "Again" puts Boop back in the room.
5. "Build" places a fan or a bouncer on the lane (tap the lane, drag to move,
   "Remove", "Done"). The objects and the bests stay after a reload
   (`localStorage`, sent to the server with `range_restore`).

Why the run starts at the open wall: a throw inside the room is the sandbox,
and the sandbox view never moves by itself. The camera moves only when the run
has started.

Money is not this session's. The run sends a generic record (event 13 and the
hook `window.__squishyRange.onRunEnd`). `docs/GAME.md` §11.2 lists upgrade ideas
for the economy session.

## 3. The flight model

All of it is in `server/range_world.py`. It acts only when the Range is on.

### 3.1 Air force on the real outline

Each windward surface triangle t (outward vector area c_t, velocity v_t
relative to the air) gets the force of the "sine law" of inclined flat plates:

    F_t = -1/2 * rho * C_max * max(0, c_t . v_t) * |v_t| * c_t / |c_t|

A face square to the flow gets the pressure 1/2 rho v^2 C_max. A face at an
angle gets that times the cosine of the angle. A lee face gets nothing. A face
in the shadow of a face nearer the oncoming air gets nothing (a depth buffer
seen from the flow, cells of 2.5 cm, depth 3 cm).

| Constant | Value | Source |
|---|---|---|
| rho | 1.225 kg/m^3 | ISA sea level, 15 C |
| C_max | 1.17 | flat plate square to the flow (Hoerner, Fluid-Dynamic Drag, 1965) |
| AIR_MIN_SPEED | 0.6 m/s | under this the force is below 0.02 N |
| AIR_EVERY_TICKS | 2 | computed at 30 Hz, held for 2 ticks (cost) |

Energy: the velocity of a triangle comes from the 11 shape-matching clusters
(v_t = A v_k). Its force goes back to the clusters by the same weights
(F_k = A^T F_t). Each cluster spreads its force over its vertices by mass. Then
the air power is sum_t F_t . v_t <= 0 at each computation, so in still air the
air never adds energy. The thin skin is never pushed in alone.

Result (G2): the drag of Boop is that of a body with Cd about 0.79 on its
outline (tucked) and 0.82 (spread). A sphere at these Reynolds numbers has
Cd about 0.47, a human body 1.0 to 1.3. Boop is between, which fits a soft
round body with limbs.

### 3.2 The flight pose

| Constant | Value | Reason |
|---|---|---|
| Spread | cluster goal offsets (arms up and out, legs apart) | the outline grows from 0.040 to 0.054 m^2 at 30 m/s |
| POSE_TAU_S | 0.10 s | muscle time constant |
| POSE_POWER_MAX_W | 40 W | bounded active power, like the body reflexes of the base |
| POSE_MAX_OFFSET_M | 0.15 m | largest goal offset |
| TUCK_FLEX | 0.25 | bones shorten by this part. At 0.30 two tets stay flipped |
| TUCK_RELAX_MPS | 3 m/s | slower than this and on the floor, the tuck lets go, so that a tumbled body takes its shape back |

The pose comes from the body: the client sends only `range_hold`. The picture
shows what the solver does.

### 3.3 The righting reflex of a spread Boop

A flying squirrel turns belly down with its spread limbs. Boop does the same:
a couple from the air, bounded by q * S * c * Cm_max.

| Constant | Value |
|---|---|
| STEER_AREA_M2 (S) | 0.12 m^2, the spread planform |
| STEER_CHORD_M (c) | 0.40 m, head to feet |
| STEER_CM_MAX | 0.15, the order of an elevator's authority |
| STEER_OMEGA | 9 rad/s, critically damped, settles in about 0.4 s |
| GLIDE_PITCH_DEG | 20 degrees nose up |
| STEER_MIN_SPEED | 3 m/s |

### 3.4 Gravity, floor and limits

Gravity is the room's (9.81 m/s^2 by default). The floor is the room's floor
plane, which has no end. The right wall plane (3) and the ceiling plane (1) are
open past the room.

| Limit | Value | Reason |
|---|---|---|
| `limits.body_speed_max_mps` (HELLO) | 40 m/s | G4 passes at 40 and fails at 45 (floor hit) |
| VERTEX_SPEED_LIMIT_MPS | 60 m/s | spin adds to the body speed |
| ROLLBACK_SPEED_MPS | 80 m/s | a vertex faster than this is a runaway |
| SPLIT_FROM_MPS, SPLIT_STEP_M, SPLIT_MAX | 21 m/s, 0.03 m, 8 | a fast body near a surface moves at most 3 cm per substep (no tunnelling into the floor) |
| RANGE_RELATIVE_FROM_M | 64 m | beyond this the cluster sums are relative to one vertex (float32 keeps 0.1 mm at 2 km) |
| keep_air | 1 | the old uniform air damping of the room is off; the real air replaces it |

### 3.5 The objects

| Object | Values | Source |
|---|---|---|
| Fan | a column of rising air, radius 2 m, height 14 m, w0 = 55 m/s at the vent, falling off with radius and height | vertical wind tunnels that people fly in blow 50 to 80 m/s. A spread Boop balances its 56.5 N where the air is about 41 m/s (3.6 m up). A tucked ball needs about 57 m/s and falls through |
| Bouncer | 1.4 x 1.6 m, membrane 0.14 m high, restitution 0.90 (energy return 0.81), tangential speed kept 0.995 per substep | a good trampoline |

Up to 16 objects, 1 m to 2 km from the open wall.

## 4. The cameras

### 4.1 Side scroll (the default view of the Range)

`client/src/range_camera.js`, class `SideScrollCamera`. The camera keeps the
room's view direction, height and lens. It moves only along x (track) and y
(pedestal). It never rolls, pitches or changes the field of view.

Each axis is one `LimitedAxis`: the axis moves its acceleration toward the
wanted value by at most jMax * dt, and the acceleration stays under aMax. The
two axes share the limits (axShare 0.86, ayShare 0.5), so the vector
acceleration stays under 6 m/s^2 and the vector jerk under 30 m/s^3.

The track:

- Forward only (x speed never below 0 during a run).
- Wanted speed v = clamp(0.9 * vx_boop + 4.0 * err, 0, sqrt(2 * aB * (err + 0.3))),
  with aB = 0.6 * aMax. The last term is a braking curve: the camera stops at
  the aim point with no overshoot past 0.3 m.
- Aim point: Boop at 38 % of the view width from the left, plus a look-ahead of
  0.25 s of travel (at most 12 % of the width).
- Dead zone: 8 % of the width on each side of the aim point. No motion while
  Boop is inside it.
- The jerk limit gives the ease in and out.

The pedestal (vertical follow) rises only when Boop is above 68 % of the view
height and comes down when Boop is below 30 %, with a slower rate (1.2 rad/s)
and a braking cap.

Pedestal or zoom: I chose the pedestal. A zoom moves the camera in depth and
changes the size of everything on the screen. That is motion toward the eye,
which is the worst kind for motion sickness, and the ground marks would change
scale. A slow pedestal moves the picture up and down only, the same kind of
motion as the track. The horizon and the hills are far away and move with a
parallax of 0.92, so the sky does not jump.

In the room (before the run starts) the camera stays exactly still. "Again"
puts Boop back in the room, and the camera goes back to the room view in one
cut (no motion between). A scroll back over tens of metres would be the
fastest motion of the mode.

### 4.2 Experimental views: "Behind Boop" and "Boop's eyes"

`ChaseCamera`. Off by default. Settings has a group "Experimental views" with a
warning text, one switch, and a second switch for the raw eyes view. Reduced
Motion locks the group off. When it is on, one button cycles the view: Side,
Behind, Eyes in the Range, and Room, Behind, Eyes in the sandbox.

- The up vector is always the world up, so the horizon is level.
- The view direction turns at most 90 degrees per second (`turnToward`).
- The pitch stays within 25 degrees.
- Behind: 1.6 m behind and 0.55 m above Boop, looking 1 m ahead, following the
  heading of the velocity (held under 1 m/s).
- Eyes (stabilised): at the head, looking along the heading with the same
  limits. Eyes (raw): looks where the head looks, with the same turn limit and
  a level horizon.

## 5. Decisions

| Decision | Reason |
|---|---|
| The Range is a server mode with hooks, not a new solver | one solver for the room and the Range. The room stays bit-identical (test) |
| The air force through the clusters | exactly dissipative, and the skin is never pushed in alone |
| The air at 30 Hz | cost (G7). The force changes slowly at these speeds |
| Relative sums only beyond 64 m | the f64 sums cost 19 % in the room. f32 relative sums cost nothing and keep precision at 2 km |
| Positions as f32 (the default encoding) with the Range | the u16 position encoding is clamped to the room box. PROTOCOL.md §10.6 |
| HELLO body speed 40 m/s | the highest speed that passes G4 |
| Tuck relaxes only on the floor | a tumbled tuck in the air kept tets flipped. On the floor it lets go and the get-up runs |
| Fan 55 m/s | at 45 m/s a spread Boop sank. 55 m/s is inside the range of real wind tunnels and makes the spread and tuck differ |
| Camera acts only after the run starts | the sandbox view never moves by itself |
| Pedestal, not zoom | section 4.1 |
| Settings group added from JS | `controls-2` owns the Settings layout. One `append` is the smallest edit |
| No shake, roll, zoom punch or flash anywhere | the owner gets nauseous |

## 6. Gates

Measures: `python tests/server/measure_range.py` (CPU, this PC),
`node --test tests/e2e/test_range_camera.mjs`, and the browser job
`tests/tools_mac/jobs/range_run.cjs` on the M6.

### G1: one finger plays the full loop

Not measured on the Mac: at 00:53 the owner moved the priority to the core loop, and the long runs were stopped. Local smoke runs (CPU only, no GPU): 2/2 loops on 1280x720 and 2/2 on 390x844, 0 console errors, "Again" back in the room in 110 ms (by the hook).

### G2: air model, energy, repeat

Drag and lift against the model (pose held, steady speed):

| Pose | Speed | Outline m^2 | Drag model / measured N | Lift model / measured N | Error |
|---|---|---|---|---|---|
| tuck | 5 | 0.0358 | 0.431 / 0.428 | 0.048 / 0.048 | 0.8 % |
| tuck | 15 | 0.0369 | 3.997 / 3.999 | 0.488 / 0.488 | 0.07 % |
| tuck | 30 | 0.0400 | 17.457 / 17.455 | 3.099 / 3.099 | 0.01 % |
| spread | 5 | 0.0342 | 0.389 / 0.394 | 0.080 / 0.080 | 1.25 % |
| spread | 15 | 0.0597 | 6.748 / 6.763 | 1.750 / 1.750 | 0.22 % |
| spread | 30 | 0.0535 | 24.055 / 24.104 | 5.112 / 5.112 | 0.20 % |

Pass (all within 10 %).

Repeat: 5 seeds, distances 52.95, 52.69, 52.66, 52.99, 53.07 m. Spread 0.77 %.
Pass (within 2 %).

Energy (KE + PE + the solver's strain energy, 25 m/s at 35 degrees, tolerance
0.05 J per tick): **FAIL**.

| Variant | Airborne ticks | Largest gain in one tick | Bounces E_after / E_before |
|---|---|---|---|
| passive (no pose) | 270 | +4.94 J | 0.66, 0.48, 0.48, 0.52, 0.71, 0.29 (pass) |
| tuck | 292 | +3.06 J | all under 0.63 (pass) |
| spread | 336 | +14.8 J | up to 1.07 (fail). The muscles did 196 J of work |

Where the passive gain comes from (the same flight with switches off):

| Switches | Gains over 0.05 J | Largest |
|---|---|---|
| all on | 7 ticks | +4.94 J |
| body reflexes off | 8 | +4.86 J |
| reflexes and stand pose off | 6 | +2.26 J |
| reflexes, stand pose and **air** off | 19 | +4.64 J |

The gains come in the ticks just after a take-off from the floor: the strain
energy falls (about -9 J) and the kinetic and potential energy rise more (about
+14 J). They stay when the air is off. So they come from the base solver's
elastic model (shape matching is not a conservative potential, and
`strain_energy` is an estimate), not from the Range. The air itself is
dissipative by construction (3.1). The gate is measured as written and fails.

### G3: spread against tuck, per material

25 m/s at 35 degrees. "Spread" = held from the start, "apex" = held from the
top of the arc. Fan at the measured landing point of the tuck.

| Material | Tuck m | Spread m | Gain | Fan: tuck / spread m | Fan gain | Speed kept at landing: tuck / spread | Ratio |
|---|---|---|---|---|---|---|---|
| Jelly | 93.9 | 87.6 | -2.2 % | 86.2 / 82.2 | -4.6 % | 0.83 / 0.77 | 1.08 |
| Gummy | 75.5 | 79.4 | +5.2 % | 74.2 / 79.0 | +6.5 % | 0.79 / 0.71 | 1.11 |
| Rubber | 74.8 | 82.5 | +11.9 % | 75.1 / 77.6 | +3.4 % | 0.69 / 0.71 | 0.98 |
| Dough | 54.1 | 56.8 | +4.9 % | 54.2 / 55.6 | +2.5 % | 0.14 / 0.25 | 0.56 |

**FAIL** (needs spread +25 % and a tucked landing keeps 15 % more speed).
These numbers are from before the glide membrane (section 10). With it, at
30 m/s, spread from the top of the arc flies +16 % on Jelly. G3 is not
measured again.

Why, in physics: a spread Boop has a lift to drag ratio of about 0.2 (5.1 N
lift, 24 N drag at 30 m/s). Lift equal to the weight (56.5 N) needs about
45 m/s. Boop cannot glide. More area means more drag, so on a ballistic path
the spread flies about the same or shorter. A real person is the same: a
skydiver spread belly down falls at about 55 m/s and has almost no glide. Only
a membrane (a flying squirrel, a wing suit) gives a lift to drag ratio of 1.5 to
2.5. The tucked landing keeps more speed only on the softest material (Jelly,
Gummy), because the ball rolls. On Rubber and Dough the spread limbs act like
skis.

A way to pass without fake physics, for the owner and the economy session: a
"wing suit" upgrade (a membrane between the arms and legs, real panels with a
real lift to drag ratio). With it, spread is the long-flight pose, and the gap
between spread and tuck grows with each upgrade. This is in `docs/GAME.md`
§11.2. I did not build it: it is a new body part, and `limbs` owns the pieces.

### G4: speed

| Speed | Kind | NaN | Inverted after rest | Volume after rest | Max radius m | Pass |
|---|---|---|---|---|---|---|
| 30 | flight | no | 0 | 0.996 | 0.40 | yes |
| 30 | floor hit | no | 0 | 0.996 | 0.38 | yes |
| 40 | flight | no | 0 | 0.996 | 0.48 | yes |
| 40 | floor hit | no | 0 | 0.996 | 0.38 | yes |
| 45 | flight | no | 0 | 0.996 | 0.48 | yes |
| 45 | floor hit | no | 25 | 0.996 | 0.44 | **no** |
| 50 | floor hit | no | 120 | 0.988 | 0.41 | no |
| 60 | flight | no | 3597 | 0.52 | 0.56 | no |

Highest passing speed: **40 m/s**. Pass. HELLO reports
`limits.body_speed_max_mps` 40.

### G5: side scroll

By construction (20 synthetic flights, frame times 40 to 75 Hz): max |a| 5.97
m/s^2, max |jerk| 29.8 m/s^3, the track never goes backward. Roll, pitch and
FOV cannot change (the camera only translates). The camera does not move while
Boop stays in the room (600 frames). Pass.

Not measured on the Mac: at 00:53 the owner moved the priority to the core loop, and the long runs were stopped. Local smoke: roll, pitch and FOV constant; camera state |a| 5.16 m/s^2, |jerk| 25.8 m/s^3; no sign change of the x speed; the sandbox camera did not move.

**Framing FAIL, by arithmetic.** A launcher sends Boop to 25 m/s in under 0.1 s.
A camera that starts at rest and accelerates at 6 m/s^2 needs 4.2 s to reach
25 m/s. In that time Boop is about v^2 / (2a) = 52 m ahead of it. To keep Boop in
the middle 60 % of the width, the view must be at least 52 / 0.3 = 170 m wide,
and then Boop (0.4 m) is a speck. So "a <= 6 m/s^2" and "Boop in the middle 60 %
in 99 % of frames" cannot both hold for a fast launch with this view. I kept
the comfort limits (the owner gets nauseous) and an off-screen pointer shows
where Boop is while the camera catches up. Ways out, for the owner: (a) a
higher acceleration limit only in the first second of a run, (b) a slow dolly
back (no FOV change) at the launch, or (c) count the framing only after the
camera has caught up.

### G6: experimental views

By construction (10 tumbles each, hard bounces, a head that spins): up vector
always the world up (roll 0), max turn 90.0 deg/s, pitch within 25 degrees.
Pass.

Not measured on the Mac: at 00:53 the owner moved the priority to the core loop, and the long runs were stopped. Local smoke: off by default, the view button hidden, Reduced Motion locks the group, Behind turns at most 90 deg/s with roll 0.

### G7: cost

CPU stand-in on this PC, `measure_range.py`:

| Measure | Room | Range | Ratio | Pass |
|---|---|---|---|---|
| Idle tick | 2.078 ms | 2.025 ms | 0.974 | yes |
| Launch and flight, median tick | 2.621 ms | 2.824 ms | 1.078 | **no** (needs 1.05) |
| Flight at 10 m and at 1 km | 2.879 ms | 2.800 ms | 0.973 | yes (1 km costs the same) |

The flight costs 7.8 % more than a throw in the room: the air force (30 Hz) and
the substep split near the floor. The room's own tick does no air work, so
the two are not the same work. **FAIL** as written.

60 fps on a phone: not measured (the Mac run was stopped).

### G8: pictures

Not measured on the Mac: at 00:53 the owner moved the priority to the core loop, and the long runs were stopped. Local shots of each element exist from the smoke runs (not committed: `out/` is not tracked). The two videos: not made.

### G9: tests

- `pytest tests/server -q --deselect tests/server/test_soak.py::test_free_mode_memory_soak`:
  149 passed, 1 skipped. Pass.
- `node --test tests/e2e/*.mjs`: 152 tests, 151 pass. The one failure is
  "Python reference codec unpacks JS-encoded INPUT and COMMAND" (known, allowed).
  Pass.
- `docs/PROTOCOL.md` §9 documents every wire change: HELLO.limits and
  HELLO.range, SCENE.range, the commands `range`, `range_hold`, `range_end`,
  `range_place`, `range_remove`, `range_clear`, `range_again`, `range_restore`, the run record,
  event 13, the f32 positions. Pass.

Under the load of the host tonight, 5 replay tests failed in a first full run:
they compared the slow-tick flag of the snapshot, which comes from the wall
clock. Main has the fix for two files (c2712ee, picked into this branch). The
same one-line mask is now in `tests/server/test_reflexes.py` too.

## 7. What failed

- G2 energy: +4.94 J in one tick, passive, at take-off after a bounce. Also with the air off: the base solver's elastic model.
- G3: spread +12 % at best (Rubber), tucked landing better only on Jelly and Gummy, before the glide membrane. With it: +16 % (Jelly, 30 m/s, spread from the top). Not measured again per material.
- G5 framing: incompatible with a <= 6 m/s^2 for a fast launch (section G5).
- G7 flight: +7.8 % against a room throw.
- 45 m/s into the floor leaves 25 tets flipped (so HELLO says 40).
- Replay tests: they failed at random under CPU load (the slow-tick flag). Fixed with c2712ee from main and the same mask in `test_reflexes.py`.

## 8. Notes for other sessions

For big dawg (`recover`):

- The energy gain at take-off after a bounce (G2 table) is in the base solver,
  with the air, the reflexes and the stand pose off. `strain_energy` does not
  follow the energy that the shape matching gives back.
- The airborne zero-net-force guard of the body reflexes removes the mean goal
  shift with `cluster_mass`. Then the 0.15 m clamp per cluster runs, and the
  solver moves the vertices with the weights of overlapping clusters. Both can
  leave a small net shift in flight. Not measured on its own.
- A body that slides fast on the floor can flip tets (45 m/s floor hit). The
  get-up repairs most of them in 3 to 8 s.

For the economy (`ramp`):

- Event 13 is the Range event (a = 1 start, 2 end, 3 bounce). Check that it
  does not clash with a new event number.
- The run record: `distance_m`, `max_height_m`, `top_speed_mps`,
  `air_time_s`, `bounces`, `peak_force_n` (PROTOCOL.md §10.4,
  `window.__squishyRange.onRunEnd`).

For `controls-2`: the Settings group `#settings-experimental-views` is appended
to `#settings-panel` from `range_mode.js`. The Range buttons are in their own
left column.

## 9. Merge notes

- `client/src/scene.js`: `roomRightWall`, `cameraOverride` (checked in
  `_applyCamera`), framing skipped while the override is on.
- `client/src/main.js`: one import, one `mountRange(...)`, one
  `rangeMode.update(nowMs)` in the frame loop.
- `server/toy_backend.py`: the Range hooks. With the Range off, the room is
  bit-identical (test).
- The Range needs the f32 snapshot positions (the default). The u16 encoding
  is clamped to the room box.

## 10. Core loop pass (2026-12-07, the owner's priority)

The owner: "focus less on specifics and more on getting the core gameplay loop
right". Changes:

- **Glide.** A spread Boop could not glide (lift to drag 0.2), so "hold" felt
  like nothing. Boop now has a glide membrane between its arms and legs (like a
  flying squirrel's skin, or a wing suit). Area 0.18 m^2, C_L 0.9 at the
  membrane's best angle (Boop trims it to the flight path), lift to drag of the
  membrane alone 5. Wing loading 310 N/m^2, the loading of a wing-suit pilot.
  Lift is square to the flight path in the vertical plane, so it does no work
  in still air; the membrane drag is against the motion. Full lift within 45
  degrees of belly down, none on the back. `server/range_world.py`
  `_add_glide`.
- Measured (Jelly, 35 degrees, CPU stand-in):

  | Launch | Tuck all the way | Spread all the way | Spread from the top of the arc |
  |---|---|---|---|
  | 20 m/s | 53.0 m, 6.6 m high, 4.0 s in the air | 55.3 m, 8.2 m, 6.3 s | 55.3 m, 6.6 m, 5.5 s |
  | 30 m/s | 102.3 m, 13.9 m, 5.5 s | 105.9 m, 24.4 m, 9.4 s | 118.8 m, 17.1 m, 9.5 s |

  Hold makes Boop climb and hang in the air. Release makes it dive and roll on.
  Glide at the top, dive before the landing: that flies farthest.
- Hints: "Hold to glide · let go to dive", "Gliding · let go to dive".
- Run card: the distance first, 56 px, with "New best distance!" or the best
  under it. An empty slot `[data-range-pay]` under it for the pay (the
  economy fills it from `onRunEnd`). The other measures smaller below.
- The run ends sooner: under 0.5 m/s for 0.4 s on the ground (was 0.3 m/s for
  0.6 s). From the stop to the next launch: 0.4 s to the card, one tap on
  "Again" (Boop back in the room in about 0.1 s), then the fling.

## 11. Slice 1: the progression (2026-12-07, docs/MVP.md drafts 5 and 6)

The plan of record is `docs/MVP.md`. The Range joins first. The Range is the
one wallet: a new player starts with $0 and earns only by runs. The play room
pays nothing. The test that decides is `tests/server/range_new_player.py` (a
plain player, 10 minutes of game time). All numbers below are from the CPU
stand-in.

### 11.1 Changes for the MVP

- **Slow end.** The run ends under 1.5 m/s on the ground for 0.25 s (was
  0.5 m/s for 0.4 s): no long roll to a stop. A roll at that speed adds well
  under a meter.
- **Pay.** The ramp's goals and stars still see a Range run, but their prizes
  do not pay on the Range (`server/economy.py` `_on_range_run`). No feats in
  slice 1 (`FEATS` is empty; the rows are in a comment).
- **Closed rows.** The puff and the water fill are built and tested, but
  closed (they open past wall 3). They come back when Boop's body shows them.
  Walls past 120 m are later rows.
- **Run card.** Three items: the distance with the best, the pay with the next
  buy as one tap, and "Again". A compact card for a short landscape screen.
- **Launch on the body.** At the release the back of Boop leaves faster than
  the front (15 % of the launch speed, at most 2.5 m/s; the centre of mass
  leaves at exactly the launch speed). The body squashes along the launch line
  and springs out. A better Sling is a longer band: its full stretch grows from
  0.5 m to 1.0 m, and the finger's full pull on the screen grows with it. The
  band is thicker and darker with a better Sling.
- **The one tap.** After a run that hit a standing wall, the card offers the
  Sling first (`HIT_KIT`). A wider skin or a livelier lane does not make that
  hit harder, so such a buy would not show on the next run.

### 11.2 Wall needs

The force of a hit is the impulse into the wall in the first 0.1 s of the
contact over 1/30 s (§11.3 of GAME.md). It is monotonic in m × Δv. The largest
impulse of one tick varied by ±50 % between like hits, so it is not used.

Sweep 3 (impulse force, glide trim), the plain flight rule, kN:

| Wall | Kit | Force |
|---|---|---|
| 1 | Sling 16 | 2.01 |
| 1 | Sling 20 | 3.00 |
| 2 | Sling 25 | 3.42 to 3.54 |
| 2 | Sling 30 | 4.06 |
| 3 | Sling 30, Skin 0.33 | 3.64 |
| 3 | Sling 30, Skin 0.40 | 4.54 |
| 3 | Sling 35 | 5.55 |
| 3 | Sling 40 | 9.39 |

With the launch squash and the full kit of session E (Skin 0.70, Bounce
56 %), a hit on wall 3 at 120 m is weaker: Sling 35 gives 2.8 to 3.3 kN, Sling
40 gives 3.9 kN. A big skin climbs while it is fast and then sails slowly, so
Boop arrives at 120 m slowly. This is the physics, not a fault.

The rule (`tests/server/measure_range_walls.py`): the need is the midpoint of
the median hits (3 angles) of the plain player's kit one Sling before the wall
should fall and of the same kit with the next Sling.

### 11.3 Bounce steps

Bounce levels on the open lane (walls down, Rubber, the plain flight, 35 deg):

| Bounce share | 0 | 8 % | 16 % | 24 % | 32 % | 40 % | 48 % | 56 % |
|---|---|---|---|---|---|---|---|---|
| Sling 20, Skin 0.27 (m) | 53.6 | 54.2 | 56.3 | 56.5 | 54.5 | 58.4 | 57.7 | 58.2 |
| Sling 30, Skin 0.40 (m) | 134.4 | 141.7 | 140.1 | 141.8 | 142.3 | 138.4 | 144.8 | 148.6 |

A step of 8 % is lost in the tumble of a soft landing (±3 m). The ladder is now
0, 20, 40 and 60 %.

### 11.4 Sessions of the 10-minute player

| Session | Data | Runs | Walls (run) | Best | Max runs to the next buy | Buys that show | Result |
|---|---|---|---|---|---|---|---|
| C | wall 3 need 10.4 kN, the old pilot | 48 | 2 | 120 m | 6 | not measured | fail |
| D | impulse force, glide trim, needs 2.2 / 3.8 / 5.0 / 8.5 kN, 4 walls | 50 | 4 (5, 18, 31, 44) | 466.5 m | 3 | not measured | walls pass; stuck stretches at walls were flat |
| E | MVP: 3 walls, no feats, puff and water closed, slow end, launch squash, the cheapest buy first | 70 | 2 (7, 19) | 120 m | 29 | 9 of 20 | fail: wall 3 (5.0 kN) does not break with all the kit (3.9 kN); all bought by minute 6; skin and bounce buys at a standing wall do not show |
| F | the Sling first after a stop at a wall; Sling steps of 2 m/s; bounce steps of 8 %; needs 2.1 / 3.8 / 3.85 kN | 51 | 3 (5, 19, 35) | 219.8 m | 14 | 17 of 22 | fail: all bought by minute 6; skins of 0.58 and 0.70 m² made the flight shorter at Sling 40 |
| G | prices at about 2.5 runs; skin to 0.48 m²; bounce steps of 20 %; needs 2.2 / 3.6 / 3.7 kN | 57 | 3 (9, 27, 45; minute 6.6) | 232.6 m | 2 | 18 of 21 | pass on gaps; misses: Skin 0.27 (+0.6 m), Skin 0.40 (0 m), Skin 0.48 (−10 m) |
| H | wall 3 at 100 m (need 4.25 kN), no Sling 28 | 55 | 3 | 232.6 m | 7 | 18 of 20 | fail: gaps after all was bought (skin rows of G) |
| I | skin 0.22 and 0.33 only; bounce to 80 %; needs 2.2 / 3.75 / 4.45 kN | 54 | 3 (9, 25, 35; minute 4.6) | 263.4 m | 9 | 17 of 18 | fail: all bought by minute 7.5; Bounce 80 % (−1.9 m) |

| J | wall 3 at 100 m; each buy at about 3 runs; needs 2.2 / 3.75 / 4.6 kN; no Bounce 80 % | 59 | 3 (10, 28, 42; minute 5.5) | 231.2 m | 9 | 14 of 17 | fail: last buy at minute 7.7; misses: Sling 34 at wall 3 (+3.6 %), Bounce 40 % (+0.4 m), Bounce 60 % (−1.3 m) |
| K | wall 3 need 4.55 kN (the midpoint of the session's own hits); Skin 0.27 back, priced for the lane past wall 3 | 59 | 3 (10, 28, 42; minute 5.5) | 231.2 m | 6 | 17 of 18 | the gaps pass until the last buy (minute 8.5); 6 runs with nothing to buy after it; miss: Sling 34 at wall 3 (+3.6 %) |

Session K is the state of the stable point (commit "Range slice 1, stable
point"). Measured and not met: 3 walls break at minute 5.5, not about 10;
slice 1 has 18 buys that show, so its buys end at minute 8.5 (the plain
player at 2.5 s from the stop to the next launch); Sling 34 hits wall 3 only
3.6 % harder than Sling 32; Bounce steps show at Sling 40 in some sessions
and not in others (the landing tumble).

Two findings set the data after these sessions:

- At wall 2 (60 m), Sling 26 and Sling 28 hit alike (3.54 and 3.57 kN, three
  angles): the plain player arrives in a glide. Sling 28 is not a tier, so
  each Sling buy hits harder.
- At 120 m the hits of Sling 38 and 40 (3.5 to 3.8 kN) were no harder than at
  wall 2. At 100 m they are 4.3 and 4.6 kN. Wall 3 is at 100 m, so the needs
  rise from wall to wall.
- The plain player's run is about 10.5 s (the flight, 1.5 s to aim, 1 s on the
  card, 2 s for a buy), about 55 runs in 10 minutes. Slice 1 has 17 buys that
  show, so each buy costs about 3 runs of the pay where the player buys it.

## 12. The design of record: six stages (2026-12-07, docs/RANGE.md)

`docs/RANGE.md` replaces the lane for distance (sections 1 to 11 above). This
section records the build of slice 1 to it. All numbers are from the CPU
stand-in (3004 tetrahedron vertices, 60 Hz with 5 substeps, Boop 5.77 kg).
Values marked (dv) in RANGE.md stay design values until a row here measures
them.

### 12.1 What changed in the model

- **Rigs on the shared PieceSpace.** Each stage loads its pieces into a
  PieceSpace of its own (`server/range_pieces.py`). The Range registers its
  kinds (barrier, target, foam) when a stage is built. A test fixture restores
  the kind table after each test, so the room builder's tests see only the
  room's kinds.
- **Crush by contact impulse.** A part's crush is its elastic energy per kg
  (the mean of 3 ticks) plus half the square of the speed that contacts took
  from Boop through that part over 3 ticks. The elastic term alone missed the
  hard hits of a soft body: the energy goes into the hit in one tick and comes
  back out. The launcher's plate and a pad's whole-body kick are no hit.
- **Barriers take only their need.** A barrier breaks in the substep where its
  impulse in the 0.1 s window reaches its need. It gives back the impulse of
  that substep past the need, so a strong hit does not stop Boop dead at a weak
  barrier.
- **Pay.** `SHARE_MIN` is 0.4, not 0.25 (dv). With 0.25 a repeat of the last
  stage paid more than a failed try on the newest stage on all six stages (the
  old-stage rule). With 0.4: 6.4 > 5, 10.4 > 8, 16.8 > 14, 26.4 > 22, 40 > 35.
- **The card's offers.** The answer to the last failure comes first: the gear
  of the part that gave, or the launcher used after a weak try
  (`weak_sling`, `weak_cannon`). The other launcher comes after the gear.

### 12.2 Limits from the key hits

`tests/server/measure_range_hits.py` flies the key launches of each stage and
records each part's peak crush. The limits sit between the clears (which must
stay whole with that stage's gear) and the too hard launches (which must give).
Bare limits, J/kg (the real solver's cross-check in brackets):

| Part | Stand-in | Basis | Real solver |
|---|---|---|---|
| head | 40 | the hardest clear (stage 4, Cannon 2 full, Helmet 1) reaches 62 (limit 64) | 24 |
| torso | 70 | Sling 3 full on stage 1 reaches 78 (a knock-out); stage 6 clears reach 153 in the barrel (Chest 2: 168) | 55 |
| pelvis | 64 | Cannon 1 full reaches 58 to 61; Cannon 2 from 0.8 pull goes over (the Chest Pad answers); Cannon 3 full 133 (Chest 2: 154) | 52 |
| legs | 26 | a spread landing on stages 2 and 3 reaches 26 to 29; stage 4 and 5 clears 39 (Kneepads 1: 42); stage 6 clears 58 (Kneepads 2: 62) | 38 |
| arms | 55 | no clear goes over it (stage 6 full: 49) | 36 |

Tear (a limb's stretch ratio held 2 ticks): arms 3.4, legs 3.0. The soft
stand-in stretches a limb 1.9 to 3.2 times in a launch, so the design's 1.65
and 1.70 (one bone of the real solver) pop every launch here.

The stand-in's needs (N, impulse = need / 30 N·s) against the real solver's:
stage 1 door 1200 (40 N·s; real 78), stage 2 glass 840 (28; 88), stage 3 bell
420 (14; 28), stage 4 bricks 3000 (100; 115), stage 5 shutter 1800 (60; 92),
stage 6 glass 600, timber 1350, bricks 1800 (20, 45, 60; real 55, 110, 140).
Stage 6 is lower on the stand-in because of the momentum budget: Cannon 3 at
full pull gives 34 m/s × 5.77 kg = 196 N·s, and the three barriers and the
flight between them take it all before the third barrier with the real
solver's needs. The two models agree on the order of the stages, not on the
numbers: each model needs its own table.

### 12.3 Stage changes and why

- Stage 2: the skylight is lower and wider, so the lob over the divider can
  reach it at Sling 1 and Sling 2.
- Stage 3: the bell hangs down to the floor (0.3 to 2.1 m), so a launch under
  the beam reaches it.
- Stage 5: the shutter's need is lower (1800 N), and the pad's skip lands at
  it with Cannon 2.
- Stage 6: lower needs (12.2). The proof kit is Sling 1 (not Sling 3): stage 6
  is a cannon stage, and the stuck-player check counted a Sling the stage does
  not need.

### 12.4 Proof 1 (by script): `tests/server/range_proof.py`

Stages (pull swept from 0.30 to 1.00 in steps of 0.05 at the band angle):

| Stage | Weak | Band that clears | Width | Too hard |
|---|---|---|---|---|
| 1 Cardboard Door | short, safe, pays | Sling 20 deg, 0.75 to 1.00 | 0.25 | KO chest (Sling 3 full), pays |
| 2 Skylight Drop | short, safe, pays | Sling 82 deg, 0.75 to 0.95 | 0.20 | KO head (no helmet), pays |
| 3 Bullseye Bell | short, safe, pays | Cannon 10 deg, 0.70 to 1.00 | 0.30 | KO hips in the launcher (Cannon 3), pays |
| 4 Brick Wall | soft, safe, pays | Cannon 12 deg, 0.65 to 1.00 | 0.35 | KO hips (no Chest Pad), pays |
| 5 Skip and Dunk | short, safe, pays | Cannon −8 deg, 0.80 to 1.00 | 0.20 | leg pop (no Kneepads), pays |
| 6 The Big Wall | short, safe, pays | Cannon 5 deg, 0.75 to 1.00 | 0.25 | KO hips (Chest 1), pays |

Target width 0.20: all six pass. Stage 2 at full pull flies over the skylight
(a weak run), so its band ends at 0.95.

Scripted new player (starts at 30 deg and pull 0.5, learns half of the way to
the band angle each run, pulls 0.1 more after a short or soft run, buys up to
two card offers it can pay for):

- 6 stages in 23 runs; runs by stage 4, 4, 3, 3, 5, 4. Old-stage rule: met.
  Stuck-player check (the stage's kit missing on arrival, paid by fails at 75 %
  share): at most 3 fails (stage 6: Cannon 3, $290 from $105).
- **Measured failure: time.** 4.99 minutes under the script's time model
  (1.25 s stage open, 5 s to aim, the flight, 3 s on the card, 1.5 s reset,
  1.5 s for each buy). The target is 7 to 10 minutes. The run count (23) is
  above the design trace's 17. The trace's 27 s per run would give 10.4
  minutes. A person's timing decides this, not the script.
- **Measured failure: two gaps of 4 runs to a buy.** Runs 1 to 4 (the first
  buy waits for the first clear: fails on stage 1 pay $4 to $8) and runs 15 to
  18 (Kneepads 2 at $190 on stage 5 fails of $26). All other gaps are 3 runs
  or fewer. A `SHARE_MIN` of 0.5 closes the second gap. I kept 0.4 to stay
  near the design value.

### 12.5 The page

- `client/src/range_logic.js` (pure, `tests/e2e/test_range_logic.mjs`): the
  stage's still frames (an overview of the whole rig, and a launcher view
  9.6 m wide with the launcher at 14 % and the floor at the bottom), the
  intro (1.0 s still, 0.25 s cross-fade), a critically damped follow
  (omega 5) with a lead of 2v/omega on a smoothed velocity (the follow at
  omega 3.2 lagged Boop by about 6 m), the aim from a drag, warmth and sparks,
  the ghost's colour, the card (one line, the pay, at most two buys, Again and
  Next).
- `client/src/range_view.js`: pieces by kind with a painted need bar (the
  frame is the need, the fill the best hit, green when met), the hanging bell,
  foam, pad, the sling and the cannon, the ghost (a 1.5 m stub), debris, the
  gear on Boop at the part centres (tier 1 amber, tier 2 blue), warmth glows,
  spark points, KO stars, the pop burst.
- `client/src/range_mode.js`: the flow, the input in capture phase (the room's
  toys do not see a Range click), the camera override (field of view 22 deg:
  the doors' side faces smeared at wider angles), the room's buttons that do
  not apply hidden (Reset Boop, Unlock All, Body Feel).
- `client/src/range_sound.js`: launch, break, bell, KO, pop, clear. Each one is
  short, goes through the sound engine's compressor and has its own gate.

A headless pass over all six stages at 1280x720 (SwiftShader, CPU): each clear
launch clears with its card (+$50, 80, 130, 210, 330, 500), each too hard
launch gives a KO or a pop and pays, the gear of the kit shows, 0 console
errors. Boop standing is 52.2 px tall. In flight the smallest box was 36 to 52
px: the camera scale does not change, Boop curls up.

### 12.6 Removed

`client/src/range_camera.js`, `client/src/range_gesture.js` and their tests
(the free-fling camera and gesture of the lane), and
`tests/server/measure_range.py`, `measure_range_repeat.py`,
`measure_range_walls.py`, `range_new_player.py` (the lane's measures). They are
in the git history.

### 12.7 Proof 2 (the page, automated): `tests/e2e/range_page_proof.py`

The script plays as a new player with a fresh save ($0) at 1280x720 and at
1920x1080, with a fresh server for each size: a real mouse drag that is too
soft, Again, the clear, a buy from the card, Next, through stage 3 (the Cannon
by key 2); then each tier that is left by the test hook (no money); then a too
hard launch (a knock-out) and the clear of stage 6.

| Check | How | 1280x720 | 1920x1080 |
|---|---|---|---|
| 0 console errors | the whole session | 0 | 0 |
| 60 frames a second | the page's frame rate and the stand-in's snapshots a second, valid only on a GPU (below) | CPU renderer: not valid | CPU renderer: not valid |
| Boop 48 px or more in flight | his standing height times the screen's pixels per metre at his place; his centre on the screen in each flight sample | 51.6 to 53.6 px, 85 of 85 in view (his curled box: 35 px or more) | 77.4 to 80.4 px, 67 of 67 in view |
| No text over the play space | visible text nodes below the top bar and the strip, at the launcher, in the intro and in flight | 0 in 102 checks | 0 in 80 checks |
| No shake, roll, zoom or pan | field of view, roll, the camera's distance, motion while Boop stands, two turns on one axis in 0.25 s | fov 22 only, roll 0, distance span 0, pan 0, shakes 0 | the same |
| Each buy shows at the next launch | gear on Boop, tier marks on the launchers (bought: Helmet 1, Kneepads 1, Chest 1; the rest by the hook) | all | all |
| The ghost on a retry | visible, in the colour of the last result (soft, hurt) | both | both |

The frame rate on a GPU: `tests/e2e/range_fps_mac.cjs` on the M6 (Metal) by
`scripts/mac_job.py` (jobs `range-fps1` and `range-fps2`). The clear launches
of stages 1, 3 and 6, at both sizes: median 59.9 fps in flight and at the
launcher, the worst frame 16.8 ms, the stand-in 59.7 to 60.4 snapshots a second
in flight, 0 errors. On the PC the CPU renderer takes the CPU from the stand-in
too (53 snapshots a second at 1920x1080), so the PC's numbers are not valid.

Fixes from the pass: the Spring Cannon hid Boop (a closed barrel round him at
the launcher). It is now an open trough behind him on the launch line, a plate
at his back and a coil spring that compresses with the pull, so Boop and his
gear stay in view. The launchers carry their tier (the Sling's band red, amber,
blue and rings on its stem; rings on the Cannon), so a launcher buy shows at
the next launch too. The recording showed a third: the too hard lob of stage 2
(Sling 3 at 82 deg) climbs about 30 m, and the follow, held to the rig's top,
lost Boop for seconds. Boop now comes first: the follow's target keeps him
0.8 m inside the right edge and 1.4 m under the top edge, also past the rig
(`FOLLOW.keepM`, `keepTopM`), and after each damped step a hard limit keeps his
centre 0.4 m inside the edges and 1.0 m under the top, below the stage strip
(`FollowCamera.keepInside`, never under the floor frame): the damped follow
alone lagged the 26 m/s lob at its start and at its landing. The limit moves with Boop, in his direction, so
it adds no shake. Proof 2 checks his centre on the screen in every flight
sample.

The page's test hook `window.__squishyRange` (client only, no wire change):
`onRunEnd(cb)`, `getState()` (phase, level, intro, frames, aim, ghost with its
kind and colour, gear, gearShown, launcherTier, card, lastRun, money, boopPx,
boopScalePx, restH), `launch(pull, angleDeg)`, `screenPoints()`,
`startSampling()` and `stopSampling()` (the camera each frame),
`startAudioRecording()` and `stopAudioRecording()` (proof 3).

### 12.8 Proof 3 (the recording with sound): `tests/e2e/range_record.py`

Headless Chromium records the screen (Playwright's video) and the page's own
sound mix (a test hook taps the sound engine's last node into a MediaRecorder).
ffmpeg joins them into one MP4 and cuts the page's load. Stages 1, 2, 3 and 6:
a soft try by mouse drag, the clear and a buy on stage 1; a knock-out with no
helmet and the clear on stage 2; the bell and a knock-out in the launcher on
stage 3; a soft try and the clear of the Big Wall on stage 6. The video is the
CPU renderer's screen cast (about 22 frames a second), not the GPU's 60. The
grin check needs a person: the recording goes to the orchestrator.

### 12.9 Suites

- `pytest tests/server` (without the memory soak): 226 pass, 1 skipped, after
  three tests in `tests/server/test_ramp.py` got a run record of the design of
  record (`level`, `result`, `share`). They fed a lane run (measures only) and
  expected pay; now such a record pays nothing (`run_pay`: no stage), and the
  ramp's goals are news with no prize.
- `node --test tests/e2e/*.mjs`: 175 of 176 pass. The one failure is the
  environment: "Python reference codec" starts `<checkout>/.venv`, which a git
  worktree does not have.

## 13. Main merged in, the one wallet, and the grin check (2026-12-07)

### 13.1 The merge of main

- `range` takes in main's room-free work (merge commit `ef83c47`). The play
  room keeps no money: no pill, no shop, no pay and no locks there. It keeps
  its lifted caps (`server/limits.py`: 400 m/s, the shape clamp at 21 m/s,
  the spin limit) and the Build tray.
- The Range owns the one wallet: `server/range_wallet.py` (`RangeWallet`:
  `settle`, `buy`, `to_json`, `restore` once a session, `payload` as
  `SCENE.range.wallet`). The page shows it with main's `range_money.js`: the
  pill, the motes from Boop to the pill, and the log. The browser keeps the
  save (`squishy_range_v1`) and sends it back with `range_restore`.
- The Range keeps its own launch speeds, limits and needs: the vertex limit
  60 m/s, the rollback at 80 m/s, the spin kept at 14 rad/s and no shape
  clamp on the Range. `test_the_room_limits_never_change_a_range_launch`
  holds this.
- A knock-out or a pop in the launcher stops the goal count: no bell and no
  goal after it (`range_pieces.py` `_goal_hook`, `range_world.py`).

### 13.2 The grin check (`.local/reviews/range-grin-check.md`)

1. **Debris.** The scene message hid a barrier before the hit event came, so
   no barrier threw debris. The view now keeps `debrisDone` apart from
   `broken`. A break throws 18 to 24 chunks of its material with Boop's
   speed (a pool of 96), with a sound of its material and a low thump.
2. **Sound.** On the Range, Boop's contact sounds are one landing and at most
   two fading bounces (`RangeContactGate`): none in the launcher, none while
   he rolls, none in the tally. The air sound is at 0.2 (-14 dB). The Range's
   own sounds are at 0.42 and take a slot of the budget (6 starts a second).
3. **Boop's size.** The view is 6.8 x 3.825 m: Boop stands 73.7 px tall at
   720p (was 52). The launcher sits at 20 percent of the width and at least
   1.35 m from the left edge (the cannon's breech). On a fast shot the edge
   in front of Boop keeps 0.07 s of his flight free, at most 40 percent of
   the width; while that limit holds, the follow takes his speed. A 30 m/s
   flat shot keeps Boop at 0.64 of the width or less (was 0.94).
4. **Comedy.** The warmth is a halo behind each part (1.6 r, opacity 0.12 to
   0.42), so it never covers his face. The KO stars are 0.18 m. The sling's
   pouch sits at Boop's back at his torso, and the pull draws him back with it
   (a render-only shift: `scene.setBodyRenderOffset`). The cannon's plate
   draws him back too. He snaps forward at the release.
5. **The frame.** A solid band at the top holds the bar, the stage, the picks,
   the money and the newest pay line (one line, in the bar's free middle).
   The frames keep the rig and Boop under it (`stageFrames(..., topFrac)`).
   The card is 340 px and opens on the side away from Boop and the goal he
   hit last. Posts every 3 m behind the lane with a tick each metre, and a
   lane of 1 m boards: depth and speed with no numbers.

### 13.3 The buys and the materials

- **Gaps.** Prices: Hard Hat $15 (was 30), Foam Pads $55 (was 45), Spring
  Guards $180 (was 190). The pay is as it was, so the no-farm rule holds as
  before. Proof 1's player now buys at runs 3, 5, 8, 11, 12, 14, 17, 19, 22
  and 23: no gap is over 3 runs. A cheaper Hard Hat alone moved the gap to
  stage 2 (the Foam Pads at run 4 left nothing to buy until run 8); the dearer
  Foam Pads keep a buy in stage 2.
- **Materials** (proof 1, `--part materials`, stage kit, band angle, steps of
  0.10):

| Stage | Jelly | Gummy | Rubber | Dough |
|---|---|---|---|---|
| 5 | clears at 0.90 only | 0.80 to 1.00 | clears at 0.80 only | 0.80 to 1.00 |
| 6 | no clear (arm tears from 0.60) | 0.80 to 1.00 | 0.80 to 0.90 | clears at 1.00 only |

  Dough on stage 5 is as good as Gummy. On stage 6 Jelly does not hold. No
  kit answers a tear, so once the swatches show the card adds "A firmer
  material holds together".

### 13.4 The runs on the merged branch

- **Server suite** on a clean export of `715bf51`, with the timing test out:
  225 pass, 2 skipped, 1 fails: `test_free_mode_memory_soak` (36 to 39 ticks
  in 2 s, needs 50). The same test fails on a clean export of `main` (39 to
  42 ticks), also alone on the CPU: it is not from this branch.
- **The timing test** `test_thirty_pieces_around_boop_keep_the_tick_inside_the_frame`,
  alone on a quiet CPU (no game; no simulation of mine): passes. Three
  measures of its tick: p50 5.02 / 4.94 / 4.94 ms, p95 7.56 / 8.26 / 7.47 ms
  (the gate is 11 ms at p95). In the full suite, beside the Node tests, it
  had failed at p95 12.47 ms: that number is not valid.
- **Node** (`node --test tests/e2e/*.mjs`): 202 of 203 pass. The one failure
  is the environment (the Python reference codec looks for `.venv` in the
  checkout).
- **Proof 1:** each of the six stages passes (weak, clear, band, hard; bands
  0.25, 0.20, 0.30, 0.35, 0.20, 0.25). The player clears the six stages in
  23 runs with no gap over 3 runs, the stuck-player check and the old-stage
  rule hold. Still a measured failure: 4.99 minutes under the script's time
  model (target 7 to 10).
- **Proof 2** at 1280x720 and 1920x1080: every check passes, the new ones
  too (debris, frame). Boop stands 73.7 px at 720p (110.6 px at 1080p), 72
  to 76 px at the camera's scale in flight, his smallest box in flight 50.6
  px; 0 out of view, 0 text over the play space, no shake, roll, zoom or
  pan. The frame rates are SwiftShader's (not valid).
- **Proof 3** (`tests/e2e/out/range_record/range_record.mp4`): 70.6 s with
  sound, 0 console errors. Sound starts: 44 in 71 s, at most 4 in any one
  second (budget 6): Boop's contacts 19, launches 8, breaks 8, clears 4,
  knock-outs 3, the bell 1, a pop 1. Starts in each second: 0 0 0 0 0 0 1 1
  0 0 0 0 0 0 0 1 2 1 0 0 0 0 0 0 1 0 0 0 0 0 4 1 0 0 0 1 1 2 2 0 0 0 0 0 1
  2 3 0 0 0 3 3 0 0 0 0 1 2 1 2 0 0 0 0 3 2 2 1 0 0 0.

### 13.5 With no camera motion

The view is still at the launcher and in the intro (proof 2: pan 0.0 m). It
moves only to follow Boop in flight (X and Y, critically damped, no zoom).
With no motion at all, a stage would need a still frame of its whole rig:
stage 6 is 36 m long, and at 1280 px a still frame of it gives Boop about
14 px. So the follow stays, and the closer view (74 px) is the size gain.

## 14. The second grin check: a small pass (2026-12-07)

The review (`.local/reviews/range-grin-check-2.md`) says yes. `range` took
in main `9e063b7` (a fast-forward: the same tree as `a506919`).

### 14.1 The fixes

- **Sound outside the flight.** The air sound and the stretch creak play only
  in flight on the Range (`rangeLoopLevels`: air 0.2, creak 0.25), and are
  silent at the launcher, at the aim and in the tally. The creak's level is
  new: `AudioManager.stretchScale`, passed to `SoundSynth.updateStretch`.
- **The cannon in the floor.** Each stage and each launcher keeps its own rest
  angle (`REST_DEG`: Sling 30 deg, Cannon 10 deg; then the last aim of that
  stage and that launcher). Aimed up, the cannon rises on a post
  (`cannonLift`) so that no part of the barrel goes under the floor at any
  angle from -30 to 85 deg (a test). Boop rises in it, and the shift fades out
  0.12 s into the flight. The lift is 0.14 m at 0 deg, 0.25 m at the rest,
  0.56 m at 70 deg.
- **The bell's clear** says "rang the bell" (a clear with no barrier).

### 14.2 The pace: measured, not changed

Proof 1 now prints where the time goes and plays a second player that always
pulls fully (`--persona full`; a measure only).

| Player | Runs | Minutes | Seconds a run | Flights | Aim, card, reset, buys, stage opens |
|---|---|---|---|---|---|
| steady (the proof) | 23 (4, 4, 3, 3, 5, 4) | 4.99 | 13.0 | 55.6 s | 243.5 s (time model) |
| full pull | 15 (1, 2, 2, 2, 6, 2) | 3.42 | 13.7 | 37.4 s | 167.5 s (time model) |

- The cause is the time model, not too few runs. The steady player needs 23
  runs, more than the design's trace (17 runs in 7 to 9 minutes: about 27 s
  a run). Its run is 13 s: the flight 2.4 s (simulated) and 10.6 s of
  assumed person time (aim 5 s, card 3 s, reset 1.5 s, the buys). It knows
  the band angle that it learns toward and reads nothing. At the design's
  27 s a run its 23 runs take 10.4 minutes; at 20 s, 7.7 minutes. No
  person's time is measured yet: the owner's play gives it.
- To reach 7 minutes at 13 s a run the steady player would need about 32 runs:
  stages much harder than the design's trace. I did not do that.
- A design finding for the orchestrator: at a full pull with the stage's own
  kit, stage 1 clears from -5 to 50 deg and stage 4 from -10 to 30 deg
  (stages 3 and 6: about 15 to 20 deg wide). A player who pulls fully and aims
  near the goal clears most stages in one or two runs; only the kit changes
  give "too hard". A stage 4 brick panel under a concrete lintel (aim low) or
  a hard stop close behind the goal on stages 1 and 6 would give each one an
  upper bound with its own kit.
- The first try of the script's players is at 30 deg with either launcher: a
  person sets the angle by the drag; the rest angle is only the picture. With
  the first try at the Cannon's new rest (10 deg), stage 5 cleared at once and
  stage 6 then left a gap of 5 runs: the rest angle sits inside the windows.

### 14.3 The camera in the tally, and the proofs

- Proof 2 first failed on its shake check: 1 at 720p, 3 at 1080p. Two
  causes. The check joined the samples of two runs across the cut back to
  the launcher and counted the cut as a turn: it now compares samples only
  inside one unbroken flight and tally. And in the tally the camera chased
  the rock of a Boop that comes to rest (turns of 0.6 mm and 0.2 mm, under a
  pixel): the tally now has a dead zone (`restHold`, 6 cm, a test). The
  camera holds still for a rock and moves for a roll.
- Proof 1: all six stages pass (bands 0.25, 0.20, 0.30, 0.35, 0.20, 0.25 of
  the pull), stage 5 clears with every material, the steady player has no
  gap over 3 runs, the stuck check and the old-stage rule pass. It fails only
  on its time: 4.99 minutes against 7 to 10 (14.2).
- Proof 2: PASS at 1280x720 and 1920x1080 (errors 0, Boop 73.7 and 110.6 px,
  no text over the play, camera 0 shakes, buys, ghost, debris, frame).
- Node tests 25 pass.

## 15. A full pull is always too hard (2026-12-07, the orchestrator's decision)

The orchestrator took finding 14.2 as the important one: a player who always
pulls fully must not clear a stage ("too hard and he just dies. too weak and
you dont reach the target ... player needs to calibrate force").

### 15.1 The cannon stages (3 to 6): done by the launch load

The cannon's own push is the real upper limit. Measured at a full charge
with the stage's kit, the launch load on the hips and the legs is near the
limit at every angle, and it does not change with the angle (stage 3 hips
0.90, stage 4 legs 0.94, stage 5 hips 0.82, stage 6 legs 0.93 of the old
limits). Cannon 1 reaches 49, 54 and 58 J/kg on the hips at charges 0.7, 0.85
and 1.0. Cannons 2 and 3 grow about with the square of the speed. So small
changes to the limits and the gear put each full charge over the limit, with
no hidden multiplier:

- The hips' bare limit: 64 to 56 J/kg (Cannon 1 full: 58).
- Kneepads: x1.6 and x2.4 to x1.45 and x2.1 (Cannon 2 full: 39 on the legs
  against 37.7; Cannon 3 full: 58 against 54.6).
- Chest Pad: x1.6 to x1.43, then x2.4 (Cannon 2 full: 84 to 86 on the hips
  against 80; Cannon 3 full: 133 against 134 holds, and the legs give first).
- The launch window: the load in the crush window after the plate stops
  (`launch_end_s`) is the launch's. A stage 3 full charge said "crush" (a
  hit) for a peak one tick after the plate stopped; it now says the launcher.
- Stage 5's test angle: -8 to -6 deg. Its clear area is a narrow diagonal,
  from (pull 0.60, 0 deg) to (0.95, -10 deg). At -8 deg the band was 0.15; at
  -6 deg it is 0.70 to 0.90.

### 15.2 The run card says "too hard" and what to do

"Too hard: his hips took the launcher's push and knocked him out. Pull less,
or wear a better chest pad." The part, what loaded it (the launcher's push,
the hit, or a stretch), and the answer. The advice follows the wallet's kit:
"a chest pad" when none is owned, "a better chest pad" when a tier is owned,
and only "Pull less." at the top tier or for an arm (no gear covers the
arms). Tests in `tests/e2e/test_range_logic.mjs`.

### 15.3 The sling: it cannot be too hard (needs a design decision)

Measured, not changed:

- At a full sling pull (14 m/s, the first tier), no contact goes over about
  0.78 of a limit with the Hard Hat on. Hits knock Boop out only from about
  26 m/s. The cardboard door takes at most 40 N s (about 6.9 m/s off Boop),
  so a hard stop behind the goal meets him at about 7 m/s: no knock-out. The
  hard stop of 14.2 does not work at sling or Cannon 1 speeds.
- The sling's launch load at 14 m/s stays under 0.6 of the limit, also with
  a 0.12 m band. A head-first sling did not concentrate the hits.
- So a full sling pull clears: stage 1 from -5 to 50 deg; stage 2 (Thick
  Band) at 30, 35, 40 and 80 deg; stage 3 (Thick Band) from -20 to 20 deg;
  stage 4 (Giant Band) from -20 to 30 deg.

Two designs work (maps of stage 1 with the Hard Hat, `-30` to `85` deg):

| Option | Full pull | Clear band at 20 deg | Aim at the right pull |
|---|---|---|---|
| (a) Sling tier 1 at 26 m/s on a 0.5 m band | knock-out by the launch at every angle (torso 1.35 to 2.98 of the limit) | 0.40 to 0.70 | 16 of 24 angles at 0.55 |
| (b) Spring Cannon 1 (18 m/s) from stage 1 | knock-out by the launch at every angle (hips 1.02 to 1.05) | 0.60 to 0.90 | 16 of 24 angles at 0.75 |

- (a) keeps the sling on stage 1 with a wide band. The ladder must then rise
  so that each tier still fails with the gear of its stages (about 26, 31
  and 36 m/s on short bands), so the sling becomes as fast as the cannon and
  is no longer "gentle on Boop".
- (b) has a thin margin (2 to 5 percent), and the sling leaves the Range
  (the play room keeps it).
- Either way stage 1's door frame must narrow for the aim rule.

### 15.4 Proof 1

New checks: an aim sweep at the right pull (each stage clears at half of the
angles or fewer), the part `full` (a full pull with each launcher that the
stage lets the player pick, at the scripted player's tier and at the best
tier that its money buys, with its gear at the clear), and the runs (23 or
more) in place of the time.

| Stage | Band (pull) | Aim at the right pull | Full pull, cannon (best tier) | Full pull, sling (best tier) |
|---|---|---|---|---|
| 1 | sling 20 deg: 0.75 to 1.00 | 11 of 24 (46%) | - | clears (-5 to 50 deg) |
| 2 | sling 50 deg: 0.75 to 0.95 | 6 of 24 (25%) | - | clears at 30, 35, 40, 80 deg |
| 3 | cannon 14 deg: 0.70 to 0.90 | 8 of 24 (33%) | knock-out, hips, launch | clears (-20 to 20 deg) |
| 4 | cannon 12 deg: 0.65 to 0.95 | 8 of 24 (33%) | knock-out, hips, launch | clears (-10 to 30 deg) |
| 5 | cannon -6 deg: 0.70 to 0.95 | 2 of 24 (8%) | knock-out, hips, launch | clears at 10 deg |
| 6 | cannon 5 deg: 0.75 to 0.95 | 6 of 24 (25%) | left leg pops, launch | clears (5 to 20 deg) |

- Every cannon row passes: a knock-out or a pop by the launch, it pays, and
  a full charge clears at no angle. A lower cannon tier on stages 3 and 5
  also clears at no angle.
- Every sling row fails (15.3). PROOF 1 therefore says FAILED: the 9 sling
  rows only.
- The player: 6 stages in 23 runs, the stuck check and the old-stage rule
  pass. Script time 5.01 minutes; at the design's 27 s a run, 10.35 minutes
  (no human run time measured yet).
- The materials on stage 5 each clear. The launch now loads them
  differently: at 0.80 of the charge Jelly tears an arm and Rubber knocks
  out, so their band is 0.70 only (Gummy and Dough 0.70 to 0.90). Stage 6
  (reported only): Jelly does not clear, and Dough clears only at a full
  charge, so with Dough a full charge clears stage 6 (open).

### 15.5 Proof 2 and the recording

- Proof 2 first failed on `buys_show`: the page took the gear's tier from
  its factor (1.6 and 2.4 fixed in the client), so the new factors showed no
  kneepads and no chest pad. The server now sends `kit.tiers` (each kit
  row's tier from KIT, the one home of the tier values), and the page draws
  the gear from it (a test). Then PASS at 1280x720 and 1920x1080 (errors 0,
  Boop 73.7 and 110.6 px, camera 0 shakes, buys, ghost, debris, frame).
- `tests/e2e/range_record.py --clip calibrate --stages 4`: the clip starts
  from a saved wallet with the stage's kit (the card's buys and advice match
  Boop's gear). Stage 4, a full charge: "Too hard: his hips took the
  launcher's push and knocked him out. Pull less, or wear a better chest
  pad." Again, 0.8 of the charge: "Cleared!" 22 s, sound peak 5 starts in a
  second (budget 6), console errors 0. Stage 1 waits on 15.3.
- Unit tests: Node 25, pytest 20 (the new tiers test).

## 16. The launcher decision: two identities, a framed door (2026-12-07)

The orchestrator chose neither 15.3 (a) nor (b): the two launchers get
separate identities, and stage 1 gets a frame (the design session's answer:
`.local/research/range-design/05-launcher-question.md`; that session changed
no files here). Main `6beb14c` merged in first.

### 16.1 What changed

- **Sling, the high lobber:** 18, 22, 26 m/s over fixed strokes of 0.45,
  0.60, 0.65 m, a spring push (the cannon's law, a(s) = (v^2 / L)(1 - s / L)),
  the pouch on the torso only, aimed from 0 to 85 deg.
- **Spring Cannon, the flat breacher:** unchanged (18, 26, 34 m/s, 0.30 m,
  the torso and the hips), aimed from -30 to 45 deg.
- Each launcher has its own pushed parts and aim range (`PUSHED_PARTS`,
  `LAUNCH_ANGLE_DEG`). The hello sends `sling_stroke_m`, `pushed_parts` and
  `angle_deg_by_launcher`; the page clamps the drag to the launcher's range
  and takes the tier marks from `kit.tiers`.
- **Stage 1:** the door 2.3 m high (1200 N) under a concrete lintel from
  2.46 to 6.0 m (0.3 m thick); the foam as before. Tests: weak 0.5, clear
  0.7, too hard 1.0, all at 20 deg with no kit. **Stage 2:** its layout as
  before; tests at 60 deg (0.5, 0.7, 1.0).
- The run card: "Too hard: the sling snapped his chest and knocked him out.
  Pull less, or wear a chest pad." (a test). The pouch already sat at his
  torso on screen.
- Proof 1 sweeps each launcher's own aim range (the sling 18 angles, the
  cannon 16).
- **Tuned inside the design:** Kneepads 2 $180 to $145. With stage 1 clear
  from 0.60 the player reached stage 5 $5 short of it (a gap of 5 runs) and
  then needed 4 runs to Cannon 3. At $145 it comes before the Crash Helmet
  and no gap is over 3 runs.

### 16.2 Measured

- The sling's launch load on the chest at a full pull: 87.5 (Sling 1), 127
  (Sling 2) and 179 J/kg (Sling 3). It grows with the square of the speed;
  the stroke changes it little. Limits: 70 bare, 100 with the Puffy Vest,
  168 with the Stunt Armor.
- Stage 1 (no kit): a full pull knocks Boop out through his chest at every
  angle from 0 to 85 deg (1.24 to 1.27 of the limit); the knock-out starts at
  0.90 of the pull (1.01). The design session's numbers held.

| Stage | Band (pull) | Aim at the right pull | Full pull, sling (best) | Full pull, cannon (best) |
|---|---|---|---|---|
| 1 | sling 20 deg: 0.60 to 0.85 | 7 of 18 (39%) | knock-out, chest, launch | - |
| 2 | sling 60 deg: 0.60 to 0.80 | 7 of 18 (39%) | knock-out, chest, launch | - |
| 3 | cannon 14 deg: 0.70 to 0.90 | 6 of 16 (38%) | knock-out, chest, launch | knock-out, hips, launch |
| 4 | cannon 12 deg: 0.65 to 0.95 | 8 of 16 (50%) | knock-out, chest, launch | knock-out, hips, launch |
| 5 | cannon -6 deg: 0.70 to 0.95 | 2 of 16 (12%) | knock-out, chest, launch | knock-out, hips, launch |
| 6 | cannon 5 deg: 0.75 to 0.95 | 6 of 16 (38%) | knock-out, chest, launch | left leg pops, launch |

- Proof 1: the stages, the 16 full-pull rows (each tier that the player has
  or can buy clears at no angle; each best tier fails by a named cause and
  pays), the materials, both pay rules (no buy over 3 runs away, no gain
  from an old stage) and the stuck check pass.
- **It fails on one rule: 20 runs, not 23.** By stage: 2, 3, 3, 3, 5, 4.
  Stage 1 now clears from 0.60 (2 runs; it was 4 at 0.75 to 1.00) and stage
  2 at the third try. Inside this design the windows of stages 1 and 2
  cannot sit higher: the chest knock-out starts at 0.90, so a floor of 0.70
  leaves a band of 0.15. A door of 1500 N moves stage 1's floor to 0.65 at
  20 deg but not at the player's 25 deg (still 2 runs). With Kneepads 2 at
  $180 the count is 21 but two buys are 4 and 5 runs away. At the design's
  27 s a run, 20 runs take 9.0 minutes: inside the 7 to 10 minutes of the
  time rule. RUNS_MIN stays 23 until the orchestrator decides.
- Proof 2: PASS at 1280x720 and 1920x1080.
- The recording: `tests/e2e/range_record.py --clip calibrate --stages 1`.
  A full pull: "Too hard: the sling snapped his chest and knocked him out."
  Then 0.7 at 20 deg: "Cleared!" 20 s, sound peak 3 starts in a second,
  console errors 0. Stage 4's clip (15.5) still holds.
- Unit tests: Node 25, pytest 21 (the aim range of each launcher, the
  sling's chest knock-out on stage 1).

### 16.3 The ruling: the time rule is the real check

The orchestrator accepted Kneepads 2 at $145 and dropped the 23-run minimum.
Proof 1's player passes when its runs take 7 to 10 minutes at a person's
run time of 27 s (16 to 22 runs), with both pay rules (no buy over 3 runs
away, no gain from an old stage) and the stuck check. 27 s is a design value
until a person is measured (`HUMAN_RUN_S`; the owner's play gives it). The
buy-gap rule is now part of the verdict too (it was printed only). The next
Range work (slice 2) waits for the owner's play.

## 17. Part A: Boop held in the launcher, the side scroll, a free stage width (2026-12-07)

The owner: "range needs a proper animation for boop too when launching, also
level needs to be side scrollable and much widder the distance is part of the
challenge develop a side scrolling camera for boop when launched". The
orchestrator split it: part A (this section) and part B (the wide stages of
`.local/research/range-design/06-wide-range.md`). Part B is on hold by the
owner's word ("i only want 1 range level for now ... dont start yet"):
nothing of it is built.

### 17.1 Why Boop stood beside the sling (the screenshot)

The window size was not the cause. In the room phase the server's body
stood on the floor at its standing place, 0.35 m behind the launcher's x = 0,
next to the sling's post, and the page drew him there. Nothing put him in
the pouch: the launch started from that standing pose and the plate pushed
his chest from behind. At 1280x720, 1920x1080 and 2000x994 the same.

### 17.2 The seat (decision)

- Beats 1 and 2 (the hop into the launcher, the pull) are drawn: a render
  transform of the server's body (`bodyMatrix`: a move, a turn and a squash
  round a pivot), on the skin, the face and the gear. Beats 3 and 4 (the
  release, the flight) are the physics.
- The server starts the launch from the same seat (`seat_pose`, sent in the
  hello as `seat`): the rest body, moved into the pouch (or turned head first
  into the cannon's trough) and drawn back along the aim by the pull. The
  release has no jump: in the probe the first flight frame's centre is the
  drawn seat. The client's `seatPose` gives the server's numbers to 1e-6
  (eight rows pinned in the logic test).
- The standing place moved from -0.35 to -0.80 m, so the hop has room in
  front of him. The launcher view still keeps it and the cannon's breech
  inside the left edge (checked at 4:3, the narrowest window).
- The new start moved two stage tests: stage 2's band was 0.15 at 60 deg,
  so its test angle is 65 deg; stage 3's at 14 deg, so 20 deg (the band
  probe's measures).
- The sling: a Y fork behind him, the pouch cups his back as the pull
  grows, the straps run to its ends. On the release the pouch stays behind
  him through the stroke (it does not run on ahead), then whips past the
  fork by 0.38 of the draw and settles in 0.35 s.
- The cannon: an open trough with the coil, the plate at his feet, the
  barrel lifted on its post at low angles, a recoil of 0.08 m and 7 puffs.
- A full pull's knock-out: the give event comes 0.033 s (cannon, stage 3)
  and 0.067 s (sling, stage 1) after the release; the stars and the
  knock-out sound play on it. A test holds it under 0.1 s.

### 17.3 The side scroll (what changed from the design)

The design asked for Boop at a third of the width with a lead, smooth, the
height followed only when he would leave the frame. Built as
`ScrollTarget` + `ScrollCamera` (client/src/range_logic.js), measured on 27
synthetic flights and 12 flights recorded on the server
(`tests/server/record_range_flights.py`, fixture
`tests/e2e/fixtures/range_flights.json`), each at 4:3, 16:9 and 2000x994.

- Boop at 0.30 of the width, a lead of 0.04 s of his speed, 0.45 m at most
  (a larger lead put the brake room behind him too short at 30 m/s).
- The follow: a spring (5.5 rad/s in x, damping 1.2; 3.2 rad/s in y) with a
  feed-forward of the target's own speed and, in y, of g in the air. Its
  acceleration stays under 150 m/s^2; only the edge guard may use up to
  600 m/s^2 (a dead stop at 34 m/s). The acceleration follows its command
  with a lag of 0.015 s: no step. 0.03 s overshot his speed after a steep
  launch's catch-up and let him sink to the bottom edge.
- New, not in the design: **the wall brace.** Real flights rebound off a
  wall at up to 13 m/s back; no view that follows can turn round in time.
  When his path meets a wall within 0.5 s, the view eases to a stop so that
  he meets the wall at 0.55 of the width, with room for the rebound. The
  scroll goes forward only; a rebound under 1.5 m holds the view.
- New: **the floor stop.** The floor frame is the lowest the view goes; it
  brakes late and hard enough to stop there (an early brake let him fall out
  of the bottom). Dips under the floor frame: 2 m before, 0.13 m now.
- New, from proof 2: **a stop does not turn the view back.** At stage 6's
  brick wall the brace stopped the view, it overshot by 2 cm and came back at
  0.64 m/s, then went on as he broke through: two turns in 0.05 s (a shake by
  the rule). While the target holds or goes forward, the view's stop now
  eases to zero speed, and a view stopped up to 0.3 m past its target stays.
  A longer overshoot (a dead stop from 10 or 16 m/s with no brace: 0.65 and
  1.18 m) settles back in one slow move. While a brace holds, the view stays
  wherever it stopped.
- New, from proof 2's later runs: the page steps the camera once a frame,
  and the headless CPU renderer draws 11 to 27 frames a second. At those
  rates three more faults showed (an evaluator now replays the recorded
  flights at 12 to 60 frames a second with the page's own speed code, and a
  test at 12 and 25):
  - the edge guard predicted Boop flying on through a wall, so it would not
    let the view brake at the brace point: the view ran 2 m past it. While
    the brace holds, his reach now ends at the wall's face;
  - when the wall broke, the held target jumped 2.5 m in one frame and its
    speed feed-forward spiked to 56 m/s. The feed-forward now takes the
    speed of the free target (his place and the lead), never of a jump;
  - the follow's own bound (150 m/s^2) scaled x and y together, so a hard
    brake in x held back the height's follow, which then turned late. The
    bound now acts on each axis alone; the hard 600 m/s^2 is on the whole.
  Stage 6's pad shots (pull 0.8 to 0.9) are in the fixture now (12 flights).
- New: while Boop goes forward, the target goes forward only. When he
  slows, his lead drops, and the target moved back by up to 0.3 m with him
  still going forward: the view turned back and then forward again (a
  shake by the rule at 12 frames a second).
- New: the first update after a reset has no feed-forward (it has no
  measured speed yet). On stage 6's ledge its "fall from rest" made a 2 cm
  dip and a return at the start of the flight.
- The shake rule (both tests and proof 2): the view's speed on one axis
  turns round twice within 0.4 s with a move of 2 cm or more between the
  turns; speeds under 0.05 m/s do not count.
- Result over the 90 cases at 60 Hz (12 recorded flights and 27 synthetic
  ones, 3 window shapes): no shake, no roll, no zoom (the size never
  changes), the peak acceleration 595 m/s^2, the closest to an edge 0.44 m
  (side), 0.59 m (top), 0.33 m (bottom), a dip under the floor frame of 0.09
  m at most. At 12 to 40 frames a second: no shake in 180 cases.

### 17.4 The backdrop and the goal sign

Parallax layers in the craft-studio look: birch posts every 5 m just behind
the lane (a pennant each 25 m, a tick for each metre of height), craft
cut-outs 40 m back, paper clouds and one hill strip 110 m back, the lane's
boards every 1 m. Each layer recycles a fixed pool round the view, so the
cost is the same at any width. The far plane follows the view's distance.
Before the launch, a chevron with a filling ring at the edge (the goal's
colour) points to the next goal when it is out of the view; no number.

### 17.5 The stage width from 60 to 300 m: what broke

- **The pieces past 37 m did nothing.** The Range's piece space was held
  to the room builder's 40 m (`SPACE_WIDTH_MAX_M`): on a 60 m stage Boop
  flew through the door. Fixed: the Range's space is up to 320 m
  (`RangeSpace.width_max`); the room keeps 40 m.
- **The tick time does not grow.** The broad phase keeps only the cells
  that hold a piece. Stage 1 with its door 8 m from a launcher moved to
  40, 130 and 280 m: each clears; a 2 s run took 3.6 to 5.4 s of wall time
  on a loaded CPU, the same as at 0 m.
- **Float32 far from the origin.** The shifted runs are not bit for bit the
  same: the hit force is within 8 percent (1204 to 1304 N against 1209 N),
  the spread of a pull change. A test holds 15 percent.
- **The old view** clipped the backdrop at a fixed far plane and had a
  fixed 400 m ground: replaced by the far plane from the distance, a ground
  and a lane that follow the view, and the recycled layers (tested at 60 to
  300 m).
- **The overview's scale.** The still overview frames the whole rig: at
  300 m on a 1920 px window it shows 6.4 px a metre, and Boop is a dot of
  about 2.5 px. It still shows the shape of the stage; the goal sign and
  the scroll carry the rest. Not changed: the wide stages are part B.

### 17.6 What the seat changed in proof 1

- The first full run failed on one row: stage 6, a full pull of Sling 1
  (22 m/s, the scripted player's tier there, with Chest Pad 2) cleared at
  0 deg. The bricks are the edge. Before the seat that pull hit them with
  1735 N of their 1800 N (weak at each angle); from the seat it hit 1800 N
  (a clear). It is not the pouch's height alone: with the pouch at 0.55,
  0.30 and 0.10 m the pull cleared, missed and cleared (chaotic at the edge).
- The fix, one number: the bricks need 1850 N (was 1800). The pull now hits
  1804 N and clears at no angle (a margin of 2.5 percent, thin, as the 3.6
  percent before). The cannon's band stays 0.75 to 0.95 and the clear launch
  clears. 1900 N broke the band (a weak at 0.80).
- Stage 6 with Jelly does not clear: the cannon's clear launch tears an arm
  (head first in the trough, his spread arms lie across the push, and the
  softest material stretches most). Proof 1 reports the later stages'
  materials only (the card says "A firmer material holds together"); stage 5
  with Jelly still clears.
- The stages table of docs/RANGE.md (section 4) had old needs for stages 3, 5 and 6;
  it now gives the data's.

### 17.7 A measured limit: a server behind real time

- The test "stutter" (not kept): the stand-in server runs at half speed, so
  that Boop's drawn place stalls in a quarter of the page's frames and then
  jumps. The view follows his place, so it follows the jerks: 58 of 180
  low-rate cases shake by the rule (0 of 180 with no stall).
- A speed over a window in the page's own speed code (`trackCom`) helps but
  does not cure it: a window of 0.08 s gives 30 shakes, 0.12 s gives 25,
  0.18 s gives 16. The cases with no stall stay at 0. Not built: a longer
  window makes the view late on each real turn.
- Where it comes from: the other sessions' CPU load on this machine (the
  stand-in at 26 snapshots a second, not 60). It is not a normal play
  condition. The cure, if it shows on a player's machine, is the server's
  pace (the physics repair, branch mech-1a), not the camera.

### 17.8 Results (part A)

- Proof 1: ok. 6 stages in 18 runs, 8.1 min at 27 s a run (ok 7 to 10);
  each band, each full pull and each stuck check passes.
- Proof 2: ok at 1280x720 and 1920x1080. Errors 0, the seat check passes,
  the camera has 0 shakes, no roll and no zoom, a peak acceleration of 545
  and 576 m/s^2. The page drew 15 to 26 frames a second on the CPU
  renderer, with the stand-in at 56 to 59 snapshots a second. An earlier run
  with the stand-in at 26 snapshots a second (other sessions' load) failed
  on shakes: section 17.7.
- The logic tests: 41 of 41 (the camera, the seat and the money). The Range
  server tests: 28 of 28. The server suite: 234 pass, 2 fail on time (the
  free-mode soak, 21 of 50 ticks, and thirty pieces in the tick's frame).
  Both fail the same way on the base 3b8d064 under the same load (23 of 50
  ticks): the machine's load, not part A. Rerun them on a quiet machine.
- The recording: stages 1 and 3 at 1920x1080, 48 s with sound, console
  errors 0. Each stage shows a full pull (a knock-out) and a calibrated
  pull (a clear). Sound starts: 17 in 48 s, at most 4 in one second
  (budget 6). Boop sits in the sling's pouch and in the cannon's trough.
  The file stays outside the repository.
- Part B (the wide stages) is on hold by the owner's word. None of it
  exists.

## 18. The aim repair, the launcher's look and the buy rows (2026-12-07)

The owner played part A (build web-preview-907fc9af31a7) on stage 1 with
the sling: "there is no way to shoot him forward in the range only up or
back", then "or the graphics make it look like its shooting opposite".
Later: "the slingshot/launcher/whatever device is propelling boop needs a
better animation and more clear launch/drag animation so its very intuitive
and obvious how much power/force/direction is being applied". On a run
card's buy row ("Helmet: Hard Hat / none to x1.6"): "none to 1.6x what the
heck does this mean??".

### 18.1 The cause, as measured

Real pointer drags (Playwright, 1280x720, the server stand-in) on the base
9d8e1eb, 15 cases on each launcher (sling on stage 1, cannon on stage 3):
eight drag directions from the launcher, one drag from Boop, one in open
space, two at once after a stage loads, three after Again (two of them
during the hop). The old rule launched against the drag and clamped the
angle to the launcher's range.

- Each drag with a part to the right or down (right, down, down-right) sent
  85 deg on the sling and 45 deg on the cannon. Each drag up (up, up-left,
  up-right) sent 0 deg on the sling and -30 deg on the cannon. Only a drag
  to the left gave an angle that the player chose. A player who drags
  toward where Boop must go gets the steepest shot: "only up". The stub
  pointed against the hand's motion: "looks like its shooting opposite".
- All 26 cases that launched flew forward (x_max 6.9 to 15.1 m from 2.4 m).
  "Back" came from a void run: a light pull (0.15 to 0.35) at 85 deg
  travels less than 2 m (VOID_RUN_M). The phase goes from flight straight to
  the room with no card, and Boop resets to his standing place 0.80 m
  behind the launcher. To the player that is a shot backwards.
- A press during the stage intro only ended the intro (no aim). A press in
  open space did nothing. Both read as "the control does not work".
- The screenshot's Boop, standing outside the pouch while the stub showed,
  was not reproduced: at each release on this build he sat in the seat. It
  can come from the preview's slower solver (Pyodide), where the hop can
  still run when the press comes. It is guarded now (18.2).

### 18.2 The repair: he flies along the line of the drag

- `aimFromDrag` (range_logic.js): Boop flies along the line of the drag,
  always forward. A drag back (to the left) launches against the drag, as a
  sling does. A drag forward launches along the drag, as a throw does. The
  two give the same line, so no drag gives a reversed shot. A drag within
  15 deg of straight down launches up. Then the angle is clamped to the
  launcher's range.
- The pull is the drag's length over the launcher's stroke on the screen,
  so the pouch or the plate stays under the pointer, 1 to 1 (85 px for the
  sling and 56 px for the cannon at 1280 wide). A forward drag draws the
  pouch back by the same length, on the launch line.
- Each press on the canvas in the room phase aims: on Boop, on the launcher
  or in open space, and in the intro too (the press ends it). A press during
  the hop seats him at once (`hurryHop`). The fire seats him first
  (`seatNow`). The right button cancels.
- The same 30 cases after the repair: each drag goes forward. On the
  sling, right, down-right, left and up-left send 0 deg, up and down send
  85 deg, and up-right and down-left send 45 deg. On the cannon the same
  drags send 0, -30, 0, -30, 45, 45, 45 and 45 deg (its range is -30 to
  45). Each press aims (in open space and in the intro too). He sits in the
  seat at each release.
- A light pull up still makes a void run, with the reset to the standing
  place and the hop. That is now the player's choice, shown by a short arc
  of dots, and not the result of a forward drag.

### 18.3 The dots: the stub could lie

The server path (range_world, the stand-in that the page draws), Boop's
centre at 60 Hz, against the aim's drawing over the first 2.5 m or to the
floor. 33 launches: the sling at 0, 20, 45, 70 and 85 deg; the cannon (tier
1 and tier 3) at -30, 0 and 45 deg; each at a pull of 0.3, 0.6 and 1.0.

- The old straight stub. The largest error: 32.6 deg at pull 0.3, 8.5 deg
  at 0.6, 3.2 deg at 1.0. A light shot drops at once, and a straight line
  does not show it.
- The new arc of dots (`aimArc`): the push over the stroke (the plate's
  spring, s = L(1 - cos wt), with gravity free across the line), then a
  ballistic arc. The largest error at pull 0.6 and 1.0: 2.2 deg and
  0.061 m. At pull 0.3: 6.3 deg and 0.169 m.
- Two light shots (70 and 85 deg at 0.3) pass the top of their arc inside
  2.5 m. There the angle from the seat flips and the angle metric fails
  (24 and 108 deg). The dots stay within 0.166 m and 0.09 m of the path.
- The cannon at -30 deg meets the floor 0.3 to 0.5 m from the seat. The
  dots stop at the floor, with one dot where he meets it.
- The test: `tests/e2e/fixtures/range_aim_paths.json` keeps the 33 real
  paths (written by `tests/server/record_range_aim_paths.py`). The logic
  test draws the arc for each and holds it to 0.08 m and 2.5 deg at pull 0.6
  and over, and to 0.2 m at 0.3.

### 18.4 Why the stage looked faded

Not the intro's fade: in the screenshot the sling and Boop show in full
colour. The backdrop's plywood arch (40 m back, a pale cut-out that the fog
did not touch) filled a third of the view behind the Cardboard Door stage.
It read as a faded door, the stage's name. It is now a three-lobed bush in
a green that the fog takes.

### 18.5 The launcher shows the power and the direction

- The pouch (sling) and the plate (cannon) follow the pointer 1 to 1
  (18.2). The bands stretch and get thinner (a strap's width goes as the
  root of rest length over length, from 0.4 to 1.15). The coil compresses.
- From 80% pull the launcher strains. The band's colour goes from its tier
  colour toward white-hot, its width flickers by 8%, and it trembles 4 mm
  across its line at 23 Hz. The coil trembles 6% across. Only the launcher
  moves: the camera stays still.
- The direction: an arc of 14 dots (18.3), white with a dark rim, large near
  him and smaller and fainter to the end. It shows only while the aim can
  fire.
- The release (part A, kept): the pouch whips past the fork, the plate
  punches with a recoil, and Boop's picture does not jump.
- The ghost of the last pull: 14 small dots in the colour of its result
  (green a clear, red a knock-out, grey the rest), at half strength, and at
  18% while the player aims. Small, coloured and faint, so it does not read
  as the live aim.

### 18.6 The buy rows

The card's sub-line was "none to x1.6". Each row now gives one plain line
from the data (`next_buys` sends `now_v`, `next_v` and `parts`):

| Row | Price | Line |
| --- | --- | --- |
| Sling: Thick Band | $60 | Launches him 22% faster. |
| Sling: Giant Band | $210 | Launches him 18% faster. |
| Spring Cannon: Heavy Coil | $115 | Launches him 44% faster. |
| Spring Cannon: Super Coil | $290 | Launches him 31% faster. |
| Helmet: Hard Hat | $15 | His head gets 60% tougher. |
| Helmet: Crash Helmet | $150 | His head gets 50% tougher. |
| Kneepads: Foam Pads | $55 | His legs get 45% tougher. |
| Kneepads: Spring Guards | $145 | His legs get 45% tougher. |
| Chest Pad: Puffy Vest | $80 | His chest and hips get 43% tougher. |
| Chest Pad: Stunt Armor | $240 | His chest and hips get 68% tougher. |

"Legs", not "knees": the card's knock-out lines say legs. A launcher that
the player does not have yet gets "A new launcher: N m/s at a full pull."
A logic test holds the wording (no "none", no "x1.6", a number, the part);
a server test holds the numbers.

### 18.7 What changed, by file

- Server: only `range_progress.next_buys` (three new keys, PROTOCOL 10.7).
  No change in range_world.py or room_build.py.
- range_logic.js: `AIM`, `aimFromDrag`, `aimArc`, `GEAR_PARTS`, `buyLine`,
  `cardModel` (the detail line).
- range_mode.js: the pointer handlers (any press aims, the right button
  cancels), `aimUpdate`, `fire`, `powerNow`, `aimForView`, the ghost's
  speed, `getState` (`aimDots`), `screenPoints` (`fullPx`).
- range_view.js: the dots (`arcAt`, `_setDots`, `aimDotsWorld`,
  `ghostColour`), `setAim`, `setGhost`, `hurryHop`, `seatNow`,
  `_seatBeats`, the strain in `_placePouch` and `_setCharge`, the bush.
- Proof 2 gets a "drags" check: real drags from Boop's screen point, back
  and forward, each checked for the angle sent (1 deg), the pull (0.04),
  the seat at the release, the dots and their direction (12 deg), and a
  forward flight. The recorder gets `--clip pulls`.

### 18.8 Results

- Proof 1: ok (server physics unchanged). Each band, each full pull and
  each stuck check passes. 6 stages in 18 runs, 8.1 min at 27 s a run.
- Proof 2 at 1280x720: PASS, each check. Errors 0, the seat check passes,
  0 shakes. The new "drags" check passes 4 of 4: s1 back 20 deg / 0.45,
  s1 forward 0 deg / 0.5, s1 forward 40 deg / 0.5, s3 back 20 deg / 0.8.
  Each sends its angle and pull exactly, with Boop in the seat at the
  release. Each draws 11 dots with a direction of 14.5, -4.7, 36.4 and
  18.5 deg (the arc's sag at a part pull), and each lands at 11 to 18.6 m.
- Proof 2 at 1920x1080: FAIL on the camera check only, with 3 shakes. A
  rerun gave 2 shakes, both on the y axis in the stage 2 hard launch, at a
  peak acceleration of 579 and 437 m/s^2. Each other check passes,
  drags 4 of 4. The base 9d8e1eb, run at once after under the same load,
  fails the same check (1 y shake, in another flight). The load: another
  session's print check and a test run, on the CPU all through. The
  stand-in ran at 53.7 to 55.1 snapshots a second, and Boop's place held
  still in 5% of the flight frames. That is section 17.7's limit, and the
  repair does not cause it (no camera code changed). Rerun on a quiet
  machine.
- The logic tests: 37 of 37 (range_logic), and 43 of 43 with the money
  tests. The Range server tests: 29 of 29.
- The recording (`--clip pulls`, 1920x1080, 96 s, with sound, console
  errors 0): stage 2 with the sling at 55 deg and stage 4 with the cannon at
  14 deg. Each has a light pull (0.35, back), a middle pull (0.65, pointed
  forward) and a full pull (1.0, back), all by real drags. Each of the 6
  sends its angle and pull (1 deg, 0.03). Sound starts: 23 in 96 s, at most
  3 in one second (budget 6). The file stays outside the repository.
- Not proved: the screenshot's standing Boop (not reproduced on this
  build, and guarded). The web preview (Pyodide) was not run here: it
  loads its packages from the network. No person has played the new aim
  yet.

## 19. The seat fault on the web preview, and the aim's arrow (2026-12-07)

The owner played web-preview-49373d51f9ee (the Range files of dcab4fe). His
screenshot: Boop stood on the floor beside the sling while the aim's dots
showed, and the pouch did not move. His words: "MAKE THE SLINGSHOT ACTUALLY
TAKE BOOP SLING HIM BACK AND LAUNCH IT AND MAKE THE ARROW SHOW THE
ANGLE/VECTOR/DIRECTION. LIKE I WANT TO SEE BOOP MOVE IN THE SLING WHILE IM
ADJUSTING". Section 18.1 did not reproduce this fault and guessed at the
preview's slower solver. That guess was wrong.

### 19.1 The reproduction and the true cause

- The owner's own build (the published files of that build), served
  locally, in a headed Chrome on a real NVIDIA GPU (ANGLE, Direct3D 11),
  entered as a player: the Room, Rubber, the Range, stage
  1, a real pointer drag. Boop stood at his standing place, 0.8 m left of
  the sling, at rest and at a light, a middle and a full drag. The pouch
  and the bands stayed at rest. The dots showed. This is the owner's
  screenshot.
- The cause: the web preview runs the server in the page's worker
  (server/web_entry.py). `connect()` sends the `HELLO` before
  `initialize()` loads Boop, so `HELLO.range.parts.surf_part` was `""`
  (measured: length 0 on the preview, 1528 on the Python server). The
  page's view drew the seat only when the part map was present
  (`has = pos && surf.length > 0 && ...`). So the seat beat waited for
  ever: no transform on Boop's body, no pouch, no bands. The aim still
  showed.
- Why each proof missed it: the Python server loads Boop before a page
  connects. Proof 2 reads the page's own state (in a headless browser on
  the CPU), not the pixels. The `--loading-ms` option of the server does not
  reproduce it either: the load comes before that delay.

### 19.2 The repair

- The server: `RangeWorld.hello` records when it sent an empty part map.
  From then on, each `SCENE.range` carries `surf_part` once Boop is loaded
  (`RangeWorld.scene`, `RangeWorld.surf_part_text`, and
  `ToyBackend.range_scene` binds the asset). docs/PROTOCOL.md 10.1 and
  10.2. Test: `test_range_parts_reach_a_client_that_connected_while_loading`.
  The physics is not changed (the physics session's mech-1a work in
  range_world.py is not touched).
- The page: the seat needs only Boop's body in the snapshot. The gear and
  the warmth use the part map, from the `HELLO` or from the `SCENE`
  (`setSurfParts`). Boop sits in the pouch or the trough from the first
  frame of a stage and of each Again: the stand beside the launcher and the
  hop are gone (`startHop`, `standStill`, `hurryHop`, `hopAt` removed).
- The bands: each strap is drawn from its fork tip to its end of the pouch,
  0.04 m thick, and from 80 percent of a full pull it warms to red (15
  percent at most) and thins to 75 percent.
- The aim's arrow (`aimArrow`, `arrowShape` in range_logic.js): one solid
  white arrow with a dark rim and a head, from 0.3 m off Boop along the true
  path, 0.5 m long at the shortest pull and 2.4 m at a full pull. It bends
  where the path bends and ends at the floor. When the path is too short (a
  low shot into the floor), the arrow is straight along the aim at its full
  length. At a pull of 0.6 or more its first direction is within 4 deg of
  the true path (test_range_logic.mjs, on the recorded paths). The ghost of
  the last pull hides while a drag is live.

### 19.3 The seat proof (tests/e2e/range_seat_proof.py)

- It reads the drawn pixels on the real GPU, through the Room entry, for
  each of the four materials, on a fresh web preview build (RANGE.md 9).
  Boop's pixels: a picture with him, one with his meshes on a render layer
  that the camera does not draw, and a change of hue between them (his cast
  shadow does not count).
- The negative control: the same preview build with the fault put back
  (the seat gated on the part map, the `SCENE`'s part map ignored), Rubber:
  FAIL. Boop was found standing at x 155 px with the pouch at x 384 px, and
  he did not move with the drag (errors 38, 76 and 127 px).
- One run lost its drag: the page's aim went to a pull of 1 at 0 deg with no
  move from the proof. A headed window takes the system mouse, so a mouse
  move on this computer reached the page. The proof now opens its window
  off every screen (with Chrome's throttle of hidden windows off), and it
  checks that the page's aim is the drag that it made.
- The repaired build (web-preview-1de302c6433e), 1920x1080: PASS for each
  material. The sling: Boop on the pouch at rest; he moves back with the
  pointer within 1.2 to 5.0 px (tolerance 25 px) at a light, a middle and a
  full drag; the bands run from the fork tips (gap 0 to 1 px) and stretch by
  45, 100 and 158 px. The cannon: within 1.6 to 12.3 px (tolerance 19 px):
  his centre moves about 12 percent more than the plate (he squashes
  against it); the plate moves exactly 1 to 1. After the release his drawn
  body is not behind the full draw. A run on the Python server with Rubber
  passes too.
- Not proved: a Mac (Metal) and other GPUs. The preview loads Pyodide from
  its pinned CDN, as the published page does.

## 20. The stage 1 door: "impossible to break" (2026-12-07)

The owner on the live build (the Range files of dcab4fe): "its impossible to
break the cardboard door on stage 1 now".

### 20.1 The physics did not change

The stage 1 grid by command (the server's launch command, no page): 15 pulls
from 0.30 to 1.00 and 12 angles (0 to 45 deg in steps of 5, then 60 and 85),
180 launches for each material. 9d8e1eb (part A) and dcab4fe (the owner's
build) give the same result for each launch. 3b8d064 (the MVP candidate)
is within 0.05 of a pull of them. Each material clears:

| Material | Clears (of 180) | Band at 20 deg (the test angle) | Band at 0 deg |
|---|---|---|---|
| Jelly | 44 | 0.50 to 0.75 | 0.65 to 0.75 |
| Gummy | 49 | 0.55 to 0.85 | 0.70 to 0.85 |
| Rubber | 63 | 0.55 to 0.95 | 0.60 to 0.95 |
| Dough | 34 | 0.60 to 0.90 | none (from 10 deg: 0.75 to 0.90) |

### 20.2 The cause: the length of the drag

- dcab4fe made the pouch follow the pointer 1 to 1. So a full pull was a
  drag of the launcher's stroke on the screen: 130 px at 1920 wide. At part
  A a full pull was a drag of 0.22 of the page's width: 422 px.
- Real drags on dcab4fe's files: a headed Chrome on the real GPU, 1920x1080,
  the Room entry, each material, 8 directions and 6 lengths (39, 65, 84, 104,
  130 and 260 px). Clears: Jelly 6 of 48, Gummy 10, Rubber 6, Dough 2. Only
  84 px (a pull of 0.67) and 104 px (0.82, Gummy only) along a line, and
  65 px at 45 deg (0.51) cleared. Each drag of 130 px or more knocked Boop
  out. The band that clears was about 20 px wide on the screen, and it
  ended where a drag at part A only started to build power. A player who
  drags as far as before always overshoots.

### 20.3 The remedy (cde1c19)

- A full pull is a drag of 16 percent of the page's width (`AIM.fullDragFrac`,
  `dragFullM`), or of the launcher's stroke on the screen when that is
  longer: 307 px at 1920 wide, 240 px at 1500. The pouch and the plate move
  with the pointer along the drag and travel their whole stroke at a full
  pull.
- On the screen, the stage 1 bands at 20 deg are then 77 px (Jelly), 92 px
  (Gummy), 123 px (Rubber) and 92 px (Dough) at 1920 wide, and 60, 72, 96
  and 72 px at 1500. The narrowest band (Jelly at 0 deg, 0.10 of a pull) is
  31 px at 1920.
- Why 0.16 and not part A's 0.22: the launcher must sit one full drag from
  the page's left edge, so that a full drag straight back stays on the page
  (section 21.1). At 0.22 the 10 m view shows only 7.8 m ahead of the
  launcher, and the stage 1 door (8 m out) does not show. 0.16 meets both.
- The drag proof (`tests/e2e/range_drag_proof.py`) plays proof 1 by real
  drags (RANGE.md 9).
- **Not proved:** the drag proof did not run. The owner plays a game on
  this PC, and the orchestrator holds every browser and every proof here
  until "game over". So the clear by real drags on the remedy (1920x1080 and
  1500x1190), the real-drag comparison on 9d8e1eb and 3b8d064, and the reach
  measure are open.

## 21. The camera: a wider view, smooth by design, and a planning view (2026-12-07)

The owner: "camera needs zooming out". The orchestrator's job: y shakes
smooth by design (60, 30, 16 and 10 frames a second, with stalls and at
half pace), a wider default view by measure, a planning view, and the
comfort rules.

### 21.1 The wider view

- `VIEW_M` is 10 x 5.625 m (it was 6.8 x 3.825 m). Boop stands about 75 px
  tall at 1920x1080, 58 px at 1500 wide and 50 px at 720p (it was 110 px at
  1080p).
- The measure: the goals of stages 1 and 2 are 8 m out. The launcher sits at
  16 percent of the width (1.6 m from the left edge), which is the drag of a
  full pull. So a full drag straight back ends at the page's left edge, and
  the door shows 0.28 m inside the right edge. A first try at 14 percent
  (1.4 m) put the launcher at 269 px at 1920 wide: on a window at the
  screen's edge a drag back stopped at a pull of 0.88 (0.93 at the test
  angle of 20 deg), so a full pull was out of reach. A test holds the rule
  now (`LAUNCHER_FRAC >= AIM.fullDragFrac`).
- Proof 2's size checks are shares of Boop's standing height at the play
  view's scale, from the window's width: 0.9 of it or more in flight, 0.95 to
  1.16 of it standing. These are the old 66 px and 70 to 85 px at 720p with
  the 6.8 m view.

### 21.2 Why the view shook at a low frame rate

- The page took Boop's speed for the camera from his drawn place, frame to
  frame. A page draws the snapshots as they come, so a late tick holds his
  drawn place for a frame or two, and then it jumps. That speed falls to
  zero and spikes. The height's look-ahead turns with it, and the view turns
  (section 17.7 recorded the limit for a server behind real time).
- A replay with the page's timing, through the page's own camera code:
  each recorded tick has a wall time (a fixed-rate loop: a slow tick delays
  it, and the late ticks then run back to back). The page draws at 60, 30,
  16 or 10 frames a second (each frame 0.8 to 1.2 of the mean). Under 55
  frames a second its main thread is busy for 85 percent of a frame, and a
  snapshot that arrives then waits. A frame draws Boop between its last two
  snapshots, and one with a contact at once (client/src/state.js). 13 cases:
  the four rates; a slow tick of 60 ms at each contact (16 and 30 fps);
  slow ticks of 35 to 105 ms every 12 to 42 ticks (10, 16 and 30 fps); and
  a server at half pace (the four rates). 18 recorded flights (walls,
  rebounds, knock-outs; `tests/server/record_range_flights.py`).
- With his speed from his drawn place, the replay shakes in 5 of the 13
  cases, and his centre leaves the frame in 3 of them (by up to 0.43 m).

### 21.3 The repair: smooth by design

- **BoopTrack** (range_logic.js): his place for the camera is his drawn
  place. His speed comes from the snapshots' own sim times, each snapshot
  once (a hook on `state.applySnapshot` in every phase), at the server's
  pace. In a stall his forward speed fades, so the scroll comes to rest with
  his drawn place. In the air his height's speed goes on with g. At half pace
  he shows at half speed and falls at g/4 on the screen (`gScreen`).
- **The pace** is sim time over wall time across the last 1 s of snapshots.
  The first version smoothed each step's rate: a 100 ms stall then read as
  a pace of 0.82 for about a second (the view 8 percent slow, his fall 17
  percent slow), because the burst of late ticks after it counted for
  little. The window has the pace back within two frames after the burst.
  When the stall leaves the window, the pace reads high for a frame or two
  (10.65 m/s for 10 m/s with a 0.5 s window, under 10.5 m/s with 1 s).
- **The dead band on the height** (`FOLLOW.deadM` 0.15 m, `turnHoldS`
  0.5 s): the height's target moves only where his predicted place pushes
  past the band, one way at a time. It turns back only after a whole band
  (0.3 m) and not within 0.5 s of its last turn. The proof's shake is two
  turns within 0.4 s, so the height's target cannot make one. Only the edge
  guard (Boop near an edge of the frame) can turn the view sooner.
- `groundUnder`: he is in the air only over the floor or the top of a solid
  piece under him (the launch ledge, a shelf), not over a piece beside him.
- Results: the replay through the repaired path has no shake in x or y in
  all 13 cases, at 1280x720, 1920x1080, 1500x1190 and 2000x994, three seeds
  each. The acceleration stays under 600 m/s^2, and Boop's centre is 0.34 m
  or more inside the frame. This replay is a kept test now
  (`tests/e2e/test_range_logic.mjs`, "real flights at a page's frame
  rates", with a floor of 0.25 m). It replaces the test at 12 and 25 frames
  a second, which used a perfect feed and the 6.8 m view.
- With BoopTrack, the replay passes also with the dead band off: the true
  cause was the speed. The dead band stays as the guard by construction.
- Unit tests: a late tick is no spike of his speed, half pace, a jump (the
  discontinuity flag, a speed over 150 m/s) is no speed, `groundUnder`, and
  the dead band: a free target that swings past the whole band six times a
  second turns the held target no sooner than 0.5 s after its last turn
  (with the band off: 18 turns in 3 s, and the test fails).

### 21.4 The planning view

- Before a launch, the player looks over the stage. A drag in open space
  pans, and the stage stays under the pointer. The wheel zooms round the
  pointer, from the play view out to the whole stage. A/D, W/S or the arrows
  pan. Space or "Back to Boop" (in the top band, shown only while the view
  is away) brings the view back, and so does the first press on Boop or the
  launcher. `PlanView` in range_logic.js, wired in range_mode.js.
- Comfort: only the player moves it. The wheel, the keys and the way back
  ease with a critically damped spring (95 percent in 0.4 s, no overshoot);
  a drag follows the pointer exactly. It never rolls, never goes under the
  floor frame, and shows at most 0.5 m past the stage's ends and top. A
  launch before the view is back cuts to the play view under the 0.12 s
  fade (never a fast scroll back). The flight camera is unchanged.
- **Decision: "a drag in open space aims" goes.** One gesture has one
  meaning (the owner's rule: every control plain with no guess, fewer modes
  over more hints), and a pan needs a free drag. A press aims when it lands
  within 0.7 m of Boop's centre or of the launcher's seat: 134 px at 1920
  wide, 1.8 times his height, and never under 56 px when zoomed out. The
  cursor shows it: a hand over Boop and the launcher, the four arrows in
  open space. The proofs already press on Boop (proof 2) or on the
  launcher's seat (the seat and drag proofs), so they need no change.
- Tests: it starts at the play view and moves only by input; the wheel
  keeps the point under the pointer and has no overshoot; the zoom limits;
  a drag pans 1 to 1 and stops at the floor frame and the stage's ends;
  keys and the way back go one way each; a press on Boop aims and one in
  open space pans; a new window size keeps a view that is away.

### 21.5 Changed, by file

- client/src/range_logic.js: `TRACK` (the windowed pace), `BoopTrack`,
  `groundUnder`, the dead band in `ScrollTarget.update`, `LAUNCHER_FRAC`
  0.16, the 10 m default, `PLAN`, `PlanView`, `pressAims`, `frameAt`.
- client/src/range_mode.js: the BoopTrack hook and `updateCamera`; the
  planning view (the press, the pan, the wheel, the keys, the button, the
  cursor, a launch from a moved view); the hooks give `plan`.
- server/range_levels.py: `VIEW_M`. docs/PROTOCOL.md: `view_m`.
- tests/e2e/test_range_logic.mjs, tests/e2e/range_page_proof.py (the size
  checks), tests/e2e/fixtures/range_flights.json (18 flights),
  tests/server/record_range_flights.py.

### 21.6 Not proved

- No browser ran for this section: the owner plays a game on this PC, and
  the orchestrator holds every browser, proof and timing measure here.
  Open: proof 2 at 1280x720 and 1920x1080, three runs in a row under load;
  real-GPU screenshots of the wide view and of the planning view; the feel
  of the pan, the zoom and the press area by hand.
- The replay is a model of the page's timing, not a measure of a page.

## 22. The owed proofs on the Mac lab's M6 (2026-12-07)

The owner plays on the PC, so the orchestrator moved every browser proof to
the Mac lab (scripts/mac_job.py). All numbers in this section are from the
M6: macOS 27.2.1 arm64, Chromium headless on Metal ("ANGLE Metal Renderer:
Apple M6"), the code of 8bb0dc5 and later.

### 22.1 The Python proofs on a Mac

The Macs have Playwright for Node only, and no Pillow. The stand-in in
tests/tools_mac/pwbridge gives the Python proofs `playwright.sync_api` and
`PIL.Image`: a Node process (pw_bridge.cjs) does each call, one JSON line a
call. The bridge also decodes the screenshot's pixels, so a proof reads them
with no PNG decode in Python. tests/tools_mac/jobs/range_owed.py runs the
steps in one job. Its self-test passed on the M6: calls, page events, mouse,
wheel and keys, a timeout, and the decode (equal to a decode in Python).
pytest is copied into tests/tools_mac/_vendor for a job (not committed).

### 22.2 Results of job rng-owed-1

- Drag proof, stage 1 (`range_drag_proof.py --stages 1`), each material,
  1920x1080 and 1500x1190: PASS. Each drag now records where it ends, and a
  stage passes only when a drag that clears ends inside the page. Clear
  pulls (the same at both sizes):

  | Material | Clear pulls | Window at 1920 (full drag 307 px) | At 1500 (240 px) |
  |---|---|---|---|
  | jelly | 0.50 to 0.75 | 92 px | 72 px |
  | gummy | 0.55 to 0.85 | 108 px | 84 px |
  | rubber | 0.55 to 0.80 | 92 px | 72 px |
  | dough | 0.60 to 0.90 | 108 px | 84 px |

  All the clear drags end inside the page. At 1080p a pull of 0.95 (dough,
  a knock-out) ends 1 px below the page: the drag starts at y 981 of 1080,
  and at the test angle of 20 degrees a full drag goes 105 px down (it
  would end 6 px below the page; 3 px below at 1500x1190). LAUNCHER_FRAC
  makes the full drag fit across, not down. Open: a full pull at 20 degrees
  and more needs the pointer at the page's bottom edge.
- Proof 2 with the camera check, 1280x720 and 1920x1080, three runs in a
  row: PASS 3 of 3 at both sizes. Page 60 fps in flight (the minimum) and
  at the launcher; the stand-in's snapshots 59.6 to 60.2 a second; camera:
  one FOV, no roll, no zoom, 0 shakes in about 1,290 samples a size; Boop
  50 px standing at 720p, 75 px at 1080p.
- Logic tests (node tests/e2e/test_range_logic.mjs): 49 of 49 pass.
- Range server tests (test_range.py, test_web_entry.py): 38 pass, 2 fail.
  - `test_build_preview_bundle`: the job did not push NOTICE (a fault of
    the push, not of the code). Job 2 pushes it.
  - `test_far_from_the_origin_boop_rests_like_at_home`: the largest speed
    after 90 steps at 1,500 m from the origin is 0.053 m/s on the M6
    (limit 0.05). On the PC the same check gives 0.042 m/s, and 0.003 m/s
    at the origin. The margin depends on the machine (float rounding far
    from the origin). The Range branch changes no physics (its
    range_world.py change is the seat's part map only). Not repaired here:
    the physics session owns server/range_world.py.
- Seat proof (server target): jelly PASS (sling and cannon, rest and the
  light, middle and full drags). The other three materials did not start:
  the Python server keeps the Range on between page loads, so the Room's
  material bar was hidden. The repair (0e9f381): each material starts in
  the Room on stage 1 with the sling.
- View shots: a fault in the new script (it read a screen point as a list).
  Repaired in 638e2d1.

### 22.3 The cause of Boop outside the pouch (the owner's page)

The web preview's worker sends HELLO before it loads Boop, so
`HELLO.range.parts.surf_part` was empty. The page drew the seat only when it
had the part map, so the seat never came: Boop stood at his standing place
0.8 m left of the sling, with no pouch move and no bands, and the aim dots
still showed. No proof saw it, because the Python server loads Boop before a
page connects. The repair is b2709e5 (section 19.1): SCENE.range carries
`surf_part`, and the seat needs only the body.

### 22.4 Results of job rng-owed-2

- View shots (`range_view_shots.py`, 1920x1080, entered through the Room
  with rubber; the Room's bar showed rubber chosen): PASS. A drag in open
  space panned the view 4.0 m and did not aim; "Back to Boop" showed only
  while the view was away; three wheel notches made the view 15.4 m wide
  (the stage's limit); Space brought the view back to the launcher view
  (the same frame to 0.0001 m).
- Seat proof on the web preview (the owner's page), each material: PASS.
  HELLO came with no part map (`hello_surf_part` 0), as on the owner's
  page, and the seat came from SCENE: this is the fault of 22.3, now
  repaired on a real GPU. Sling and cannon, at rest and at the light,
  middle and full drags: Boop's drawn place within 0.6 to 10.0 px of the
  logic's place, the bands stretched, the plate with him.
- Seat proof on the server, each material: PASS (Room first, 0e9f381).
- Range server tests: 39 pass, 1 fail (`test_far_from_the_origin...`,
  0.053 m/s, the same as in 22.2).
- I read the pictures: Boop in the pouch at rest, back along the aim with
  each drag, the bands stretched, the arrow longer with the pull; in the
  cannon the spring shorter with the pull. On the preview the stand-in
  label ("Web preview (stand-in physics ...)") is over the floor at the
  bottom centre of the play space. It is the preview's own label, not a
  Range change.

### 22.5 Time on the lab

Blocked 23.5 min before job 1 (other sessions' jobs held the M6's one
slot for this project; Mac 1 refused: load 16 to 22, swap 61 to 67 %), and
13.8 min before job 2 (two refusals). Job 1 ran 12.2 min, job 2 3.7 min.

## 23. Room to pull, and the player's zoom while he launches (2026-12-07)

The owner played the repair with the new look (main 910393c). His words:
"need to be able to zoom out more when im launching, also it just feels
"tight" when launching like not enough space to pull it back for power".

### 23.1 Room to pull

- The cause: the launcher sat at 16 percent of the width and a full pull
  was a drag of 16 percent of the width, so a full pull back ended at the
  page's left edge, and a pull down ended off the bottom (the floor was at
  the bottom of the view).
- The launcher now sits at 30 percent of the width (`LAUNCHER_FRAC`) and
  its launch point at 43 percent of the height over the bottom
  (`LAUNCHER_UP`). The floor frame of the flight is at the same height
  (`FOLLOW.floorFrac`), so the release does not move the view up or down.
- A full pull is a drag of 37 percent of the page's height at 16:9
  (`AIM.fullDragFrac`, `dragFullPx`), in page pixels: 400 px at 1920x1080,
  312 px at 1500x1190. A light (0.3), a middle (0.6) and a full pull lie
  120 px apart at 1080 (before: 92 px).
- The margins of a full pull's end from Boop's seat, computed for both
  launchers (the sling's seat 0.67 m over the launch point, the cannon's
  0.37 m) at every zoom: at 1920x1080 back 176 px from the left edge, down
  135 px or more over the bottom; at 1500x1190 138 px and 256 px. The logic
  test "room to pull" asserts them at 1920x1080, 1500x1190 and 1280x720 for
  zoom steps 0 to 8.
- The pointer may leave the page during a drag: the canvas holds the
  pointer capture, a lost capture comes back while the aim is live, and a
  mouse move with no button down ends the aim (a release outside the
  window that the page did not see).
- The cost: the view shows 7 m ahead of the launcher, so the stage 1 and
  2 goals (8 m out) show one wheel notch wider. The goal's chevron shows
  where they are.

### 23.2 The zoom while he launches

- The wheel zooms during the aim too (the button held). Then it zooms
  round Boop's seat (`PlanView.zoomHome`, `homeFrame`): Boop and the
  launcher keep their place on the page, so a full pull keeps its room, and
  the aim does not change (the drag is in page pixels).
- The widest view is 1.6 times the whole stage (`PLAN.outFrac`,
  `planWMax`), and wider for a tall stage: the play view scales round
  Boop's seat, so the widest view must also show the stage's top and 1 m
  of air over it under the page's band (`PLAN.airM`). The first Mac
  pictures (job rng-pull-1) showed the fault: at 1920x1080 the widest
  view of stage 1 was 2.46 times the play view, and the top of its 6.3 m
  post was under the band (the check did not count the band). Now it is
  3.05 times.
- The zoom is the player's (`PlanView.zr`): "Back to Boop", the release,
  the flight, Again, the next stage and a new window keep it. The release
  holds the zoom where it is (`PlanView.hold`), so no zoom goes on after it
  and the scale does not jump. The camera never zooms by itself.
- Readable far out: the arrow, its head and its rim grow with the zoom
  (`aimArrow(..., scale)`), so the arrow keeps its size on the page. From
  1.3 times the play view's width a white ring with a dark rim marks Boop
  (full at 1.7 times, `BOOP_MARK`).
- The lens: with the floor at 43 percent of the height, a camera at the
  view's centre saw the lane edge on. The camera now stands 20 percent of
  the view's height higher and looks level through a shifted lens
  (`LENS`, `setViewOffset`), so the frame on Boop's plane is the same and
  the lane shows from about 1.5 m up. The room's own lens comes back when
  the Range turns off.

### 23.3 The flight at his zoom

A zoomed-out flight showed two faults of the flight camera in the logic
test's recorded flights and in a probe of 520 cases (stages, launchers,
pulls, angles, frame rates, page sizes):

- Steep sling shots that stall at a contact left the top band by up to
  0.73 m: at the start of a flight the camera had no speed for Boop. The
  launch now gives the camera's track his launch speed (`BoopTrack.kick`),
  blended in over 0.3 s (`TRACK.kickS`, `kickTauS`). The worst top margin
  is now 0.25 m.
- A cannon shot at 5 deg from the stage 6 ledge turned the height's target
  up while he fell. The target no longer moves up while he falls faster
  than 1 m/s (`FOLLOW.fallNoRiseMps`).
- The probe after both: 0 of 520 cases under 0.25 m at the top, no shake,
  no side or bottom fault.

### 23.4 Tests

`node tests/e2e/test_range_logic.mjs`: 55 tests, all pass. New: room to
pull (both launchers, three sizes, zoom steps 0 to 8), the zoom keeps
Boop's seat and the widest view covers the stage with air, the zoom stays
the player's, the wheel during the aim, the release holds the zoom, the
arrow keeps its size and the mark. The drag proof now also asserts that
every drag ends inside the page. New picture proof:
`tests/e2e/range_pull_shots.py` (Mac job step `pulls`).

### 23.5 Faults that the Mac proofs found

- The run card covered a knocked-out Boop at 1280x720 (proof 2, job
  rng-pull-2, run 2, stage 4 hard: the card at 16 to 356 px, Boop at
  347 px). The card is placed when the run ends, and Boop can still roll
  back under it: at 1280 wide the card covers the left 28 percent of the
  page, and a stopped Boop rests near 30 percent (the follow's place).
  Now, while the card shows, a Boop that comes within 40 px of it sends
  it to the other side when that side is clear (`keepCardClear`).
- Proof 2's camera check counted a "shake" in run 3 at 1280x720 that was
  a cut: no room sample came between the end of one run (tally, the view
  at 14.7 m) and the next launch (flight, the view at the launcher, 5.2 m,
  3.4 s later), so the cut back to the launcher counted as a turn. The
  follow's own path was smooth. Job rng-pull-3 showed the same in run 1
  at 1280x720 after a run that the proof left in flight: 3.1 s with no
  sample, then the next flight from the launcher. A launch after a card,
  and a pause of more than 0.5 s in the sampling (`SAMPLE_GAP_S`), now
  start a new follow in the check, as a room sample did. With the check
  so changed, the recorded samples of the six runs of jobs rng-pull-2 and
  rng-pull-3 give no shake.
- The drag proof's new check (every drag inside the page) read its own
  result before it was set (a KeyError): a fault of the script. The drags
  themselves: every material cleared stage 1 at both sizes.

### 23.6 Results on the M6 (Metal, Apple M6)

- Pictures and checks (`range_pull_shots.py`, job rng-pull-3), 1920x1080
  and 1500x1190, the look on: PASS. Full pulls back, back and down, and
  down from Boop, sling (stage 1) and cannon (stage 3): pull 1.00 at the
  end of each, the pointer 136 px or more from every edge at 1080 and
  138 px or more at 1500x1190. The pointer off the page: the aim stays
  (pull 1.00), and back on the page it follows (0.50). The wheel during
  the aim: zoom 1.00, 2.07 and 3.05 at 1080 (2.46 at 1500x1190: the
  overview's width counts there), the pull and the angle the same at each
  (0.60, 20.0 deg), the arrow 306 px long on the page at each (239 px at
  1500x1190), the whole stage with 1.0 m of air over it under the band. A
  full pull at the widest view is the same drag (400 px). The release:
  the view's width the same in the flight (30.54 m), no zoom.
- I read every picture: the pointer's margins, Boop pulled back along
  the drag in the pouch and in the cannon, the arrow forward, the ring on
  Boop in the wider views, the whole stage at the widest view.
- Drag proof (job rng-pull-3), stage 1, every material: PASS at both
  sizes, every drag inside the page. Clear windows at 1920x1080 (a full
  pull 400 px): jelly 0.50 to 0.75 (120 px), gummy 0.55 to 0.85 (140 px),
  rubber 0.55 to 0.80 (120 px), dough 0.60 to 0.90 (140 px). At 1500x1190
  (312 px): 94 to 109 px. Before (307 px at 1920): 92 px.
- Proof 2 with the camera check, 1280x720 and 1920x1080, three runs (job
  rng-pull-4): PASS, PASS, PASS. No shake, no roll, no zoom, the
  acceleration 150.1 m/s^2 at most. Jobs rng-pull-2 and rng-pull-3 failed
  runs as in 23.5.
- Logic tests on the Mac: 55 pass.

### 23.7 Time on the lab

Blocked 7.4 min before job 1 and 3.1 min before each of jobs 3 and 4
(other sessions' jobs held this project's slot on the M6). Jobs ran 1.6,
11.8, 11.8 and 5.8 min.

## 24. A stage opens with its goal in view; the ground line lower (2026-12-07)

The order (after main shipped 81831ba): the default view must show the
stage's goal with no wheel. A new player must see Boop, the launcher and
the first goal when a stage opens, with a margin. The pull stays at
400 px, and the launcher stays at its place on the page. The ground line
may sit lower if a full pull down still ends inside the page.

### 24.1 The start zoom

- `firstGoalBox` (client/src/range_logic.js): the goal with the least x (a
  piece with `params.need_n`), as a box with its length and angle.
- `startZoom`: the play view scaled round Boop's seat (`homeFrame`), just
  wide enough that the goal's near 4 m (`START.seenM`) shows with 6 percent
  of the view to its right and over it under the band
  (`START.marginFrac`). At least 1, at most the widest view. `stageFrames`
  gives it as `f.start`, and the goal's box as `f.goal`.
- The zooms of the six stages: s1 1.27, s2 1.85, s3 2.45, s4 1.90, s5 3.77,
  s6 1.59. Each one is set by the goal's distance (x), at 1920x1080,
  1500x1190 and 1280x720 alike. Boop stands 59, 40, 31, 39, 20 and 47 px
  tall at 1920x1080. Before the launch his mark (`BOOP_MARK`, a white ring
  58 px round) fades in from zoom 1.3 and is full from 1.7: full on s2 to
  s5, 0.72 on s6, none on s1.
- `PlanView.zr` is null until the player turns the wheel: null is the
  stage's start zoom. A new stage (and the Range on) calls `plan.open()`
  and so opens at its own start zoom. Again keeps the player's zoom. The
  intro's cross-fade goes to the start view. The flight keeps it.
- The page's state hook gives `start: {zoom, goal}` and `plan.zoom`.

### 24.2 The seat height

- `seatUp(aspect)`: Boop's seat sits `AIM.fullDragFrac` of the page's
  height (a full pull's drag, 9/16 of the width on a narrow page) plus
  `AIM.downRoomFrac` (0.05) over the bottom: 0.42 of the height at 16:9.
  It replaces `LAUNCHER_UP` (the launch point at 0.43, the seat 0.4 m
  higher: 0.50). The floor frame of each page is the play view's own floor
  (`floorCy`); the fallback `FOLLOW.floorFrac` is 0.35.
- A full pull straight down ends 54 px over the bottom at 1920x1080,
  59 px at 1500x1190 and 36 px at 1280x720 (the cannon's Boop sits
  0.03 m under the seat: 48 px at 1080). A full pull back ends 176, 138
  and 118 px from the left edge. The ground line is 87 px lower at
  1920x1080 than before.
- The first try kept 0.09 of the height under a full pull down (97 px at
  1080). The Mac's start views showed the lane about 41 percent up the
  page on stages 1 to 4, and the near ground under it. The order lets the
  ground go as low as a full pull down allows, so the margin went to
  0.05: the lane is now about 37 percent up the page. Lower needs a
  shorter drag down (the order keeps the pull at 400 px). The
  aim stays when the pointer leaves the page (`range_pull_shots.py`
  checks it), so a pull that ends near the edge does not lose the aim.
  On stages 5 and 6 Boop's launcher stands on a ledge, and the floor is
  lower on the page.

### 24.3 The camera at the start zoom

The replay of the 18 recorded flights at the start zoom (the logic test
"real flights at a page's frame rates") found y shakes that zoom 1 did not
have. Two causes, two fixes:

- At the top of a lob the feed-forward carried the view past the held
  target (the dead band), and the spring brought it back: a turn. Now a
  held target behind the view's last way stops the view there in 0.05 s
  (`FOLLOW.holdStopS`), and the view stays while the target holds. The
  edge guard and the floor frame's brake still may turn it (a first try
  that let the stay override the edge guard let Boop leave the bottom of
  the view in stage 6).
- The look-ahead put the top of his path at 0.8 of the play space (the
  floor sits higher in a wider view scaled round the seat), over the
  band's 0.75 line. There the band took over and pushed the stopped view
  up again: two more turns (s2, sling, a full pull at 85 deg, 1500x1190,
  16 and 30 frames a second). The look-ahead's top is now at most 0.72
  (`FOLLOW.riseUnderBandFrac` under `bandHigh`).
- The test now replays every flight at zoom 1 and at the start zoom: no
  shake, Boop 0.25 m or more inside the frame. 57 logic tests pass on
  this PC (a few seconds of node, under the PC hold).

### 24.4 The proofs

- `range_pull_shots.py`: a new first step, the start view of each of the
  six stages (`SIZE_start_sN.png`, no overlay), with the launcher and kit
  of each stage's clear test. It checks the zoom (the stage's start zoom),
  the goal's near part in the view under the band, and Boop and the
  launcher on the page under the band. The full pulls' least margin is
  now 30 px (the pull down ends 0.05 of the height over the bottom, by
  design). The middle zoom level is two wheel notches from the start
  zoom (four notches reached the widest view at 1500x1190: the check
  "aim the same at each zoom" failed on the script, not the page).
- `range_page_proof.py`, the camera check: the distance must hold within
  each sampled launch (aim to card), not over the whole session. Each
  stage opens at its own zoom, so five stage zooms give five distances
  (the first Mac run failed on that alone: the span within each launch
  was 0 in all six runs).
- `range_page_proof.py`: Boop's size in flight and at the launcher is
  measured against the play view's size over the view's zoom. At each
  stage open the frame row checks the start zoom and the goal in view.
- `range_seat_proof.py`: it measures at the play view (wheel up, then
  Space), as main does, so the two can be compared. At stage 1's start
  zoom one band read 19 to 51 percent band-coloured at a middle or full
  pull (the floor is 50). I first took the aim's arrow (it keeps its
  page size) as the cause. That was wrong: the band fails at the play
  view and on main too (24.5). I read the picture: both bands run from
  the fork tips to the pouch.
- `range_view_shots.py`: after three wheel notches out from stage 1's
  start zoom the view is 22 m wide and holds the whole stage, so the
  planning view's limits put it on Boop's view (not "away"). The check
  takes that as a pass. `range_seat_proof.py` presses key 2 up to three
  times for the cannon (the page drops a key that comes too early: one or
  two of the four materials timed out on it in each of the first two
  runs).

### 24.5 Results on the M6 (Metal, Apple M6)

- Job rng-start2 (the final page): the pull shots at 1920x1080 and
  1500x1190: PASS. The six stages open at s1 1.273, s2 1.852, s3 2.445,
  s4 1.898, s5 3.773, s6 1.586. The first goal's near part shows with
  115 px to the right edge at 1080 (90 px at 1500x1190) and 157 px or
  more under the band. Boop stands 59, 41, 31, 40, 20 and 47 px tall at
  1080. The full pulls end 52 px or more from each edge (the cannon
  pulled straight down) and read pull 1.00. The aim at three zooms (1.27,
  1.83, 2.54): the same pull and angle, the arrow 307 to 309 px.
- Logic tests on the Mac: 57 pass. Drag proof at both sizes: PASS.
- Proof 2 with the camera check, 1280x720 and 1920x1080, three runs:
  PASS, PASS, PASS. No shake, no roll, the distance the same within each
  launch (five stage zooms: 18.4 to 35.4 m), the acceleration 151 m/s^2
  at most, Boop at least 0.9 of his size at each zoom (31 px at 1080,
  21 px at 720 on stage 3).
- Job rng-start3: the view shots: PASS.
- The seat proof: FAIL, on main too. Job rng-seatbase ran it on main
  (7c1ae50, no start zoom): the sling's second band 21 to 40 percent
  band-coloured at a middle or full pull (the floor is 50), and the
  cannon's full pull 17 to 19 px off (the tolerance is 14.6). Section 23
  did not run it, so the failure came in with 81831ba or the look. On
  range at the play view the same, and the cannon's middle pull is
  15 to 18 px off (main: 12 to 14 px). At the start zoom (job rng-start1)
  the cannon was 1 to 9 px off. Not repaired here: another session runs
  seat jobs on the Mac now (`seat-all`), and the picture shows Boop in the
  pouch with both bands.
- I read the six start views at 1920x1080 (and the first run's): Boop,
  the launcher and the first goal in each one; Boop's ring from s2 on;
  on s1 to s4 the lane about 37 percent up the page, the near ground
  under it; on s5 and s6 the launcher on its ledge and the floor lower.

### 24.6 Time on the lab

Blocked 6 min before job rng-start1 (other sessions' seat-all-1, fly-all1
and orch-live-i24b), 2 min before rng-start2 (seat-all-2), 6 min before
rng-seatbase (seat-all-3) and 2 min before rng-start3 (fly-gpu2). Jobs ran
14.3, 14.5, 1.8 and 2.4 min.

## 25. The pan left and right, and the aim gauge (2026-12-08)

The owner played the live build: "much better but camera needs to be able
to pan left and right in circumstances where its appropriate", and "add a
UI mechanic to indicate the relative angle and power generated for the
launch device so its visual". Job 1 of the orchestrator's order of
2026-12-08 (job 2, the shop, follows).

### 25.1 Why he did not find the pan

`tests/e2e/range_pan_shots.py --baseline` on main (cee52aa), job
rng-panbase, 1920x1080, stage 1 with the sling:

- Before the aim the pan worked: D held 1 s moved the view 4.49 m, a
  300 px drag in open space 1.99 m, and "Back to Boop" came back. But
  nothing on the page said so (no sign at the edges; only the cursor in
  open space).
- During the aim: D held 1 s moved the view 0.00 m (the keys panned only
  while no aim was live).
- After the run (Boop at rest, the run card up): A, D and a drag moved
  the view 0.00 m, and "Back to Boop" did not show. That is where a
  player looks back at the launcher or on to the goal.
- At stage 1's start view the left end of the stage already holds the
  view: A does nothing there, on main and now (now no left tab shows).

### 25.2 The pan (client/src/range_pan.js)

- During the aim the keys pan the planning view (the room's key gate
  `!s.aim` is gone). The pull is a drag in page pixels from the press, so
  the pull and the angle do not change, and the launch is the held aim.
- After the run, `LookPan`: an offset over the flight camera's frame at
  the first pan (its base). The keys, a drag in open space and the edge
  tabs move its goal; a critically damped spring (PLAN.omega) moves the
  offset. Its limits are the planning view's (0.5 m past the stage's
  ends and top, never under the floor frame). While it is away or on its
  way, the camera shows base + offset (`cam.cut`); at home the follow goes
  on from the base with no jump. The run card keeps its side while the
  look is away (`keepCardClear` waits).
- In flight the follow camera only: the keys do nothing.
- The edge tabs: a soft white tab (38 x 84 px, a dark chevron, no text)
  at each page edge, 62 percent down, while there is more stage that way
  (`planEdges`, `LookPan.edges`: more than 1 percent of the view's width).
  A press and hold pans as a held key. During the aim they show dim and
  take no press.
- "Back to Boop" shows before the launch and after the run while the view
  is away. Its Space key shows only before the launch (after the run
  Space is the card's).

### 25.3 The aim gauge (client/src/range_gauge.js)

- `gaugeGeom` (plain geometry, node tests) and `createAimGauge` (an SVG
  over the play with no pointer events, and a small box in the top bar).
- The dial: centre at Boop's seat at rest (`view.seatAt(restAngle, 0)`,
  it holds while he is drawn back), radius 0.11 of the page's 16:9 height
  (119 px at 1080, 84 to 132 px), the same at every zoom. An arc from
  flat (from -30 deg for the cannon) to straight up, the launcher's own
  range solid, a tick each 15 deg (long at 0, 45 and 90). The needle
  (0.72 to 1.2 radii) is dark on a light rim: the aim's white arrow runs
  along it.
- The meter: 1.1 radii behind Boop (the hand drags down and back, so the
  meter stands over its path), from 0.08 under the centre to 1.12 over
  it. A dark track, a light fill that warms from a pull of 0.8 (as the
  launchers' strain), the share under `pull_min` lighter, a cap at the
  top (a full pull: the launcher's own limit).
- The ghost: `s.ghost` (the server's last run: its launch angle and pull)
  when it is the same launcher, as a notch outside the arc and a notch
  and a line on the meter, in its result's colour (`view.ghostColour`).
  The ghost now also clears when the launcher changes.
- The top bar: "45° · 70%" and "last 35° · 70%" with the result's dot,
  during the aim only. No numbers over the play.
- When the player pans the launcher off the page during the aim, the
  gauge stays whole in the page (46 px from the sides: clear of the
  tabs; under the top band).
- It reads `s.aim` (or the test aim): the same angle and pull that the
  arrow draws and `fire` sends.

### 25.4 The hook lines in range_mode.js

The pan and the gauge live in their own modules. range_mode.js has only
hooks (another session's branch `fly` edits `renderCard`, `renderDrawer`
and the loadout; none of them changed here). On the branch after this
change: the module comment (13 to 20), the imports (39, 40), `look` (195),
`tabDir` (229, 230), the home button's key and click (288, 289, 291), the
tabs and the gauge on the page (344 to 348), the follow branch with the
look (623 to 630), the room's keys during the aim (642 to 644), `panDir`
(651 to 661), the look's reset at the room and at the flight (787 to 790:
the ghost clears on a new launcher; 801; 828), `keepCardClear` (993),
`aimRange` (1238 to 1242, used in `aimUpdate` 1249), the cursor (1324,
1325), the press and the drag after the run (1359, 1391), the pan keys
after the run (1484), the per-frame call (1616), `updatePanUi` and
`lookDrag` (1620 to 1665), and `getState` (1776 to 1778).

### 25.5 The proofs

- `tests/e2e/range_pan_shots.py` (Mac step `pan`; `panbase` runs it with
  `--baseline`): 1920x1080, rubber, the Room entry. Stage 1 with the
  sling: before the aim D, A, a 300 px drag, the right tab, "Back to Boop";
  during the aim (0.8 at 35 deg) D, then the release; after the run a key
  toward the side with a tab and back, a drag, a tab, "Back to Boop" (its
  text has no Space then); in flight D (no look); stage 6: the tab at the
  start view and half way; the gauge: a last shot, Again, then 0.35, 0.7
  and 1.0 at three angles for the sling (stage 1) and the cannon (stage 3)
  at the start zoom and the widest. Each pan is sampled: the camera's
  distance, fov and roll stay, and it moves one way with no turn back.
- Logic tests (61): the edge tabs on stages 1 and 6, `LookPan` (no input
  no move, one way while held, no overshoot, the stage's end holds it, a
  drag keeps the stage under the pointer, back home with no overshoot,
  the base holds while away), and the gauge (its radius from the page
  only, the needle at the angle, the meter at the pull, the ghost, the
  gauge kept in the page, the same angle and pull as `aimFromDrag`).

### 25.6 Results on the M6 (Metal, Apple M6)

- Job rng-pan3 (the final page): the pan shots PASS, 16 checks. Before the
  aim D 1 s: +4.49 m, A: -4.49 m, a drag: +1.99 m, the right tab: +4.49 m.
  During the aim D 1 s: +4.49 m with the pull 0.80 and the angle 35.0 deg
  the same, and the server launched 0.8 at 35 deg. After the run (Boop
  knocked out near the launcher): D +3.85 m, A back -3.85 m, a drag
  +1.99 m, the tab +3.85 m, "Back to Boop" home, the card up all the time.
  Flight: no look. Stage 6: the right tab at the start, both half way
  (+12.8 m). The gauge: 12 of 12 read the aim; its radius 118.8 px at
  zooms 1.27, 2.45, 2.54 and 3.28. No turn back, no zoom, no roll in any
  pan. No console errors. Logic tests on the Mac: pass.
- Job rng-pan2 (the same page before the Space fix): proof 2 with the
  camera check, 1280x720 and 1920x1080, three runs: PASS, PASS, PASS (no
  shake, no roll, the distance the same within each launch, the
  acceleration 150.7 m/s^2 at most, zero console errors). The pull shots at
  1920x1080 and 1500x1190: PASS (the aim at three zooms, full pulls, the
  pointer off the page, the release keeps the zoom).
- Not run: the seat proof (it fails on main too, 24.5) and the drag proof.
- I read the pictures of rng-pan2 (pan states, s6 tabs, the 12 gauge
  pictures as crops at full size) and rng-pan3's top bar after the run.
  The first gauge (rng-pan1) had a white needle that vanished on the
  white arrow, a pale fill on a pale track and a grey ghost that hardly
  showed; it went off the page when the player panned during the aim.
  The restyle (25.3) fixed each one.

### 25.7 Time on the lab

Blocked 6.1 min before rng-panbase (other sessions' fly-final3 and
look-h1), 0 before rng-pan1, 7.1 min before rng-pan2 (look-h2) and 3.4
min before rng-pan3 (look-h3). Jobs ran 0.6, 1.7, 9.1 and 1.6 min.

## 26. The shop: one screen instead of two buys on each card (2026-12-08)

The owner, after his play of the live build: "i want a separate shop/item
menu instead of just havign 2 things popup ater every level". The order:
remove the two buy cards, one Shop screen that the player opens himself (a
button in the top bar and an offer on the run card), every item by class
with its tiers, prices, plain lines, owned and equipped state, the locked
ones with what opens them, the money pill; buy and equip there; the economy
numbers as they are; the layout as data. docs/RANGE.md section 7 ("The
shop") has the design.

### 26.1 The server: the ladder and the worn tier

- `RangeProgress.payload` gives each kit row its whole ladder (`tiers`:
  name, value, price, `free_at` for the Spring Cannon's first tier), the
  tier worn (`worn`) and the lowest tier to wear (`wear_min`).
- `RangeProgress.worn`: the tier that the player wears when it is under
  the owned one (gear's 0 takes it off). The kit's physics (`boosts`) and
  so Boop's drawn gear use the worn tiers. A buy wears its new tier. The
  save keeps `worn` (only when it is not empty); a restore reads and checks
  it.
- `range_equip {key, level}` (docs/PROTOCOL.md section 10.3): no money
  moves; a tier not owned or under `wear_min` is error `range`. The prices
  and the values are unchanged (KIT is their one home).

### 26.2 The client (client/src/range_shop.js)

- `SHOP`: the layout as data (the classes, their kinds and order, the
  words). `shopModel`: plain logic (node tests); `createShop`: the screen,
  the top bar's button and the card's offer.
- A tier's state: on (worn or fitted), owned ("Wear" or "Fit"), buy, short
  (the money still to go), free (with a clear), later (after the tier
  before it). Gear's "None" row shows only when a tier of it is his. A
  launcher has "Use" from stage 3, before a launch (the same rule as the
  top bar's pick).
- The card's offer is the wallet's first next buy (the answer to the last
  failure first, then the cheapest), as the card's first buy was.

### 26.3 The hook lines in range_mode.js

`fly` (another session's branch) edits `renderCard`, `renderDrawer` and the
loadout. Touched here, in lines on the branch after this change: the import
(41); the card's children (325: `cardBuys` leaves the card but stays
defined, because `fly`'s `renderCard` sets `cardBuys.hidden`); the shop on
the page (350 to 355); `renderCard` loses its buy block (old 1026 to 1039,
14 lines; nothing added there); `refreshUi` (1078 to 1080: the Shop button
shows in the room and the tally, the model each SCENE); the keys while the
shop is open (1480 to 1488); `getState` (1802, 1803: `card.offer` in place
of `card.buys`, and `shop`). For the merge with `fly`: its free-kit card
(the field course) hides `cardPay` and `cardBuys`; it should also hide
`shop.offer` (one line).

### 26.4 The proofs

- `tests/e2e/test_range_logic.mjs`: the shop's model (classes, tiers,
  states, plain lines, the locked cannon, Use, the offer).
- `tests/server/test_range.py`: the ladder and the worn tier (pure), and
  `range_equip` on the stage (the kit and the seat follow).
- Proof 2 (`range_page_proof.py`) buys through the shop: the card's offer,
  the first buy that the wallet pays for in the order of the wallet's next
  buys (as the card did), then Escape; a new check `shop` (no buy button
  on the card, the offer shows, Escape closes, the card stays).
  `range_record.py` buys the same way.
- `tests/e2e/range_shop_shots.py` (lab step `shop`): two plays at
  1920x1080 by the Room entry: a new player (the shop with nothing owned,
  the locked cannon, the card's offer, a buy, take off and wear, the hat on
  stage 2), and a save with some owned on stage 3 (Use, Fit).

### 26.5 Results

On the M6 (Metal, Apple M6):

- Proof 2 (rng-shop1), 3 runs of 3 PASS at 1280x720 and 1920x1080, every
  check, 0 console errors. The new `shop` check passes in each: the card
  has no buy button, its offer shows ("Hard Hat · $15", then "Foam Pads ·
  $55", then "Puffy Vest · $80"), the shop buys (s1 the Hard Hat; s2 the
  Foam Pads and the Thick Band; s3 the Puffy Vest), Escape closes it and
  the card stays. `buys_show` passes: each buy shows at the next launch.
- Logic: 62 of 62 pass.
- The shop pictures (rng-shop2): 14 of 14 checks PASS, 0 console errors.
  The first try (rng-shop1) failed: the script used four calls that the
  lab's Playwright stand-in does not have (`Page.inner_text`,
  `Locator.first`, `is_enabled`, `add_init_script`). The script now reads
  the page by `evaluate`, and play B sets its save on a static page of the
  same origin before the game page.
- The server tests did not run on the M6 (no pytest there). On the PC
  (after the owner's hold ended): tests/server/test_range.py and
  test_web_entry.py, 45 of 45 pass.

On the PC (RTX 4080 SUPER, D3D11): the shop pictures pass 14 of 14 (runs
pc-shop2 and pc-shop4). Run pc-shop1 timed out once at the stage 1 launch
(play A, after the shop closed); the same steps alone launched at once,
and three later runs passed: no cause found, other sessions loaded the PC.
Run pc-shop3 failed only on a 404 of the static page where play B sets its
save (the browser's own request there, not the game's); the script now
ignores errors only while it sets the save.

Read by me: the shop with nothing owned (M6 and PC), the run card with its
offer, the shop after the buy (the Hard Hat worn, "None" to take it off,
the offer's item in focus), the shop with some owned on stage 3 ("Use" on
the cannon, "Fit" on the Sling, "Buy $55" in reach), and Boop in the Hard
Hat on stage 2. The tier text wrapped narrow in the first picture (the
action column took half of the row): fixed before the M6 run.

### 26.6 Time on the lab

Blocked 2.9 min before rng-shop1 and 2.8 min before rng-shop2 (other
sessions' jobs). Jobs ran 6.0 and 0.5 min.

## 27. The long courses: Boop is the star (2026-12-08)

The order (from the orchestrator, after real-GPU pictures of the live build): the framing of the
Brick Viaduct and the Open Field is the biggest visible fault. The Viaduct opened 98 m wide and the
Field 67 m (Boop a few pixels inside the ring); the result card showed about 80 m (a hurt Boop at
rest was about 12 px); the flight was as wide. Three faults in the flight code: (a) the bar counted
on to 88 m while the card said 28 m, and a knocked-out run set "Best 28 m"; (b) the Field's window
slid only in the flight; (c) the card frame (see above). The rule stands: no zoom, shake or roll
that the player did not cause. docs/RANGE.md ("The long courses: Boop is the star") has the design.

### 27.1 The server (the three faults)

- `server/range_flight.py` `LONG_FAIL_END_S`: 1.0 s to 14.0 s. A hurt run on a long course ends
  when the limp body rests (`LONG_REST_*`), at most 14 s after the break. The run's distance is then
  where he lies: the bar, the card and the record give one number.
- `server/range_world.py`:
  - the tick's Field window: it slides in `flight` and `tally`;
  - `tick_end`: the live update of `field_best_m` is gone (it kept the distance at the break:
    the "Best 28 m");
  - `_finish_run`: the Field's best is set at the end of a whole run only (`not run.gave`);
  - `scene`: `run.hurt` (a part gave out in this run).

### 27.2 The client

- `client/src/range_logic.js`:
  - `LONG`, `isLongRow`, `longFrames` (the start zoom at most stage 1's), `longFlightHome` (the
    flight's floor 17 percent of the height over the bottom);
  - `ScrollTarget.leadCfg` (the long lead: 0.07 m per m/s, at most 16 percent of the width, eased),
    and its height on a long course takes his own smoothed vertical acceleration (`gEff`): in the
    Viaduct's fan the view trailed him by g / omega^2 and he rode the top edge;
  - `RestSettle` and `quinticTo`: the settle on Boop after the run (a minimum-jerk path from the
    view's own place, speed and acceleration; a spring version came back 0.2 m);
  - `keepAxis` `toGo` and `ScrollCamera.step` `keep.catchUp` (long courses only): the edge guard took
    the follow's catch-up command as held for 0.6 s and capped it, so the 2.3 m that the view lost at
    the launch never came back (Boop stayed at 38 percent of the width). On the short stages the
    cap stays: there it holds the view from a turn at a rebound (two real-flight checks found
    turns when it was off);
  - `ScrollCamera.place` (the settle's path).
- `client/src/range_mode.js`: `frames` (`longFrames` with stage 1's frames), `updateCamera` (the
  long home, the lead rule, the settle in the tally, `catchUp`, his own fall for the keep),
  `settle.reset` at the launch, `s.runHurt` from the scene, `renderCard` (the Field's best: none
  for a hurt run), `barTruth` for the bar, and `getState` (`settle`, `runHurt`, `bar`).
- `client/src/range_flight_ui.js`: `fieldBar` (one truth: the flight's farthest point, after the
  run the run's own distance; no best from a hurt run) and `runMax`.

### 27.3 The proofs

- tests/e2e/test_range_logic.mjs: three new tests (the long start, floor, lead, launch catch-up
  and updraft; the settle; the bar). tests/server/test_range_flight.py: a hurt Field run ends at
  rest, sets no best, the window slides in the tally, and a whole run sets its own distance.
- tests/e2e/range_long_shots.py (new; Mac step `long` in tests/tools_mac/jobs/range_owed.py): the
  pictures of the order through the Room entry. The Field's swoop rule runs in the page each frame
  (Space as key events): from Python it came 30 to 50 ms late (256 m against 433 m on the PC). If no
  try passes 500 m, a real run is moved ahead to 470 m in its flight by `test_place`, and the facts
  say `placed`. The rest pictures wait for the visible card (the hurt look holds it at opacity 0,
  class `rg-wait`, until he lies still).

### 27.4 The results

- Logic tests 67/67. tests/server/test_range_flight.py with tests/server/test_range.py: 40/40.
- tests/server/range_flight_proof.py on the PC: ALL FLIGHT PROOFS: PASS (the flight table, the
  Viaduct with the cannon and the sling, the Open Field with best 730.6 m and its 1.5 km soundness,
  the determinism after Again).
- Proof 2 (range_page_proof.py, 1280x720 and 1920x1080) on the PC: ok, zero console errors. On the
  Mac M6: 3/3.
- range_long_shots.py, real GPU at 1920x1080 through the Room entry, zero console errors:
  - PC (RTX 4080 SUPER, D3D11), final run: all checks pass. The Viaduct and the Field open 12.734 m
    wide, the same as stage 1 (Boop 60.2 px against 60.3 px; before 98 m and 67 m). The full pull
    fits. In the flight at 20 m, Boop is at 0.24 of the width while the view moves at 24 m/s, at the
    same zoom. The fan glide keeps him under the top edge. At rest with the card, Boop is in the
    middle of the width at about 60 px: a knocked-out Boop on the boards (KO, "wear a helmet") and
    one on the fan's cushion (KO, "wear a chest pad"). The Field: a real run to 601 m (no move), the
    frame at 515 m (bar "515 m Best 515 m", Boop 62 px with the wings at 0.23 of the width), and the
    card "Flew 601 m! Best: 601 m." with the bar "601 m Best 601 m" (the best before was 247 m).
  - Mac M6 (Python poll, Rubber 0.82): all checks pass, a real 515 m frame, the run ended KO at
    595 m with the bar 595 m and the card "(595 m, Best 0 m)": one truth, and no best from a KO.
- I read each picture myself (PC pc-long2, pc-long4, pc-long6; Mac rng-long1).

### 27.5 Failures and open findings

- The Field's 500 m on the PC: the earlier PC runs did not pass 500 m (Python poll 256 m, the
  in-page rule with Rubber 433 m, Gummy 218 to 335 m, the server rule at 0.85 knocked him out at
  117 m four times). The final PC run reached 601 m with the server rule at 0.85 (Gummy). The run
  is a lottery of the swoop timing: the `test_place` move stays in the script as the last way to a
  500 m frame, and the facts then say `placed`.
- Mac, the Field's end at 595 m: Boop was not in the picture. He probably lay inside the blue skip
  cushion (the PC's 601 m picture shows him on top of one). This is a look or sim finding for the
  sessions that own the cushion and the injuries, not a camera fault: the view was on his place.
- In the page the Viaduct's scripted runs often end KO (the 0.80 run with the fan, and all the
  bare-armour runs). The server proof's skill runs clear in the band 0.70 to 0.85. The full pull
  (1.00) knocks him out at the launch (crush_launch), with the cannon and the sling.

### 27.6 The six short stages

Stage 5 opens 37.7 m wide (Boop 20.4 px). At stage 1's zoom (12.7 m) he is 60.3 px, three times
larger, but the pad and the shutter go off the page. My judgement: a closer start helps (a cap near
2.0 in zoom keeps the goal near the edge and doubles Boop), but it changes the 2026-12-07 rule "the
goal in view", so it is the owner's choice. Not applied. Both pictures: pc-long2 and rng-long1,
`s5_start` and `s5_closer`.

### 27.7 Lab time

Mac M6 (step `long` and proof 2): blocked 4 s, ran 462 s. The PC ran five picture runs, proof 2
and the flight proof (427 s) while two other sessions ran: no timing number from these runs counts.

### 27.8 After the merge of the hurt physics

`origin/main` (the hurt session's detached limbs, `server/range_hurt.py`) merged into `range` with
no conflict. Again on the PC: the server tests (test_range_flight, test_range, test_range_hurt)
46/46, the logic tests 67/67, test_range_look_hurt 8/8, ALL FLIGHT PROOFS: PASS, and
range_long_shots.py play A: all checks pass, zero console errors. I read the hurt rest picture:
the knocked-out Boop lies at 0.53 of the width, 59 px, the card shows.

## 28. The short stages at the start zoom's cap, and the hidden Boop on the fan (2026-12-08)

The order (the orchestrator, after it shipped section 27): (1) apply the cap near 2.0 to the short
stages' start zoom. Boop at 20 px on stage 5 is worse than a goal one pan or one wheel notch away.
Where the cap hides the first goal, make the way to it plain with no text over the play space: the
edge tab on that side pulses once when the stage opens, and the course map in the top bar shows the
goal. (2) Find out why Boop was not in the Mac's picture of the end of a 595 m Field run.

### 28.1 The cap

- `client/src/range_logic.js`: `START.capZoom` 2.0. `stageFrames` keeps the zoom that shows the goal
  as `fit` and opens at `start` = min(fit, cap), with `goalHidden`. `longFrames` sets `goalHidden`
  again after its own cap. At 1920x1080: s1 1.27, s2 1.85, s3 2.0 (fit 2.45), s4 1.90, s5 2.0 (fit
  3.77), s6 1.59. Boop on s3 and s5: 38.4 px (before 31 and 20 px).
- `client/src/range_pan.js`: `PAN_TAB.pulseS` and the tabs' `pulse(side)`: one CSS pulse of the
  shown tab (a scale to 1.22 and back in 0.9 s, none with reduced motion), and a count (`pulses`).
- `client/src/range_mode.js`: `s.tabPulse` is set when a new stage opens. `updatePanUi` pulses the
  tab on the goal's side at the first frame in which the stage is open to play (after the intro, no
  aim). A pan of the player first, or a goal in view, drops it. `stageMapRow` gives the top bar the
  stage's row when its start hides the goal. `getState`: `start.fit`, `start.hidden`, `tabs.pulses`.
- `client/src/range_flight_ui.js`: `stageRow`. The side map shows for such a stage, with each goal
  marked by a ring in its colour (filled when met in this run). The long courses' map is as before.
- The goal sign at the page's edge was already there (`goalSign`): it shows where the goal is.

### 28.2 The hidden Boop on the fan

The cause, from the Mac's picture (`rng-long1/long/1920x1080_field_end_card.png`, before the look's
dressed pieces): the plain fan of `client/src/range_flight_view.js` had a housing and a rim, a box
0.22 m tall and 1.36 m deep across the lane. The server's fan is air only (no collider), so a limp
Boop lay on the lane inside the box at its left end (595.4 m). The view had settled on him: his
goo mark shows at the box's end, in the middle of the page. It was a client draw fault, not a sim
or camera fault. Since the look's dressed pieces (main a01c29a), the plain housing is hidden and the
dressed fan is a flat grate (its frame in front of the lane is 0.07 m tall). Now the plain fan is a
flat grate too (0.05 m), so no path draws a solid over a body that the physics lets through.

Play D of `tests/e2e/range_long_shots.py` puts a launched Boop down hard on the fan by `test_place`:
at 596 m (KO) he lies on the grate and shows beside the card. Over the fan's middle (604 m, KO) the
limp body hangs in the column until the run ends at the 14 s limit, and the view settles on him in
the air. That is the sim's updraft on a limp body: it is not hidden, so it is a note for the sim
owner, not a fault of the view.

`test_place` had never worked from the picture scripts: the shared `Server` started without
`--test-commands`, so the server refused it and the page logged nothing. `Server(test_commands=...)`
in `tests/e2e/range_shop_shots.py` now starts it with them for plays B (its 500 m fallback) and D.

### 28.3 The proofs

- tests/e2e/test_range_logic.mjs: the start test checks `fit` for the goal and `start` at most the
  cap (stages 3 and 5 hidden at 1920x1080, stage 3 one notch away); the long-course tests read `fit`.
  67/67.
- tests/e2e/range_page_proof.py: at a stage's open with `start.hidden`, the goal is past the right
  edge, and the goal sign, the right tab after one pulse and the top bar's map show.
- tests/e2e/range_long_shots.py: play C is now stages 3 and 5 at the cap (during the pulse, after it,
  then one wheel notch and one pan); play D is the fan.

### 28.4 The results (PC, RTX 4080 SUPER, D3D11, other sessions running)

- Logic tests 67/67. The look tests: flight 9/9, hurt 8/8, quality 9/9, shade 2/2. No server file
  changed since section 27 (its server tests 46/46 and ALL FLIGHT PROOFS: PASS stand).
- Proof 2, 1280x720 and 1920x1080: ok, zero console errors. Stage 3 opens at 2.0 (fit 2.445) with
  the goal past the right edge, the goal sign, the right tab after one pulse and the map. The least
  standing Boop at 1080p: 38.3 px (before 31.4 px).
- range_long_shots.py at 1920x1080 through the Room entry, zero console errors, all checks pass:
  - C (`lab/pc-cap1`): stages 3 and 5 at 2.0, Boop 38.4 px; the bell is in view after one wheel notch
    (2.4) and the shutter after one pan (zoom kept).
  - D (`lab/pc-cap2`): a KO Boop on the fan's grate at 596 m shows beside the card. At 604 m he hangs
    in the column (above).
  - A and B again (`lab/pc-cap3`): as in section 27. A real Field run to 526 m (the 515 m frame),
    KO at the end on a fan's grate: he shows, the bar and the card say 526 m, the best stays 278 m.
- I read each new picture myself: s3 and s5 (pulse, start, wheel, pan), both fan rests, the Field's
  end.

## 29. A new player's play of the live page, and four fixes (2026-12-08)

The order (the orchestrator): play the live page as a new player from start to end (the Room, the
Range, stage 1 to 6 from $0 with real drags, the Shop with the money earned, each kind of failure,
Again, R in flight, the pan, the wheel, the ghost mark, Back to Boop, both long stages with the free
kit, each material and both launchers, a reload), record what breaks or confuses, fix what lies in
my area (controls, camera, framing, shop behaviour, flow) after a merge of `origin/main`, and list
the rest for the other sessions.

### 29.1 The play

Headed Chrome on the PC's GPU at 1920x1080, one persistent profile, against
web-preview-1ecdb1744777 and then the new interface web-preview-9f2e4aa6e5e4 (main d9b659d). The
browser cache must be cleared before each load (CDP `Network.clearBrowserCache`): a profile kept the
old build's files after the deploy. The pictures, the log and the full list of findings are in the
scratchpad (`lab/live-play/`, `FINDINGS.md`), not in the repo.

- Stage 1 to 6 from $0: 19 runs (4, 2, 1, 4, 1, 7), about 2.7 min of scripted play, about 8.5 min
  at a person's 27 s a run. The money earned paid for every buy that was needed. Zero console
  errors in eight segments. The short stages' sim: 59.6 frames a second of the wall clock; the
  long flights': 38 to 58 (slow motion on the web page, for big dawg).

### 29.2 The fixes

- **One meaning for Space under the card.** After a pan under the card the top bar showed "Back to
  Boop" and the card "Next stage Space": Space started the next stage. Now, while the look is away
  from Boop (and not on its way back), Space brings it back, the "Back to Boop" button shows the
  key, and the card's buttons show R and Enter (`cardKeys` in `client/src/range_logic.js`;
  `s.lookAway` in `updatePanUi` and the key handler of `client/src/range_mode.js`).
- **The card's offer names the card's answer.** "Pull less, or wear a chest pad." came with the
  offer "Hard Hat $15", and "wear a better helmet" with "Foam Pads $55". `next_buys` in
  `server/range_progress.py` put the answer first only when the wallet held its price. Now gear
  that answers a hurt part comes first also when it is out of reach, with the money still to go. A
  weak run's launcher stays first only when the wallet holds it: with it always first, the economy
  proof's player went 5 runs with no buy on stage 5 (the rule is 3 or fewer: "buy gaps: OVER 3").
- **A reload opens the newest open stage.** The client sends `range_level` once after the save's
  restore, before the player enters (`resumeLevel`; `s.resumeStage`). The server takes a stage
  while the Range is off (no rig is built then).
- **The side log's word.** "test pay" was a developer's word. Now "64% force" (the share of the
  goal's force, the number of the card's "took 64%"), "clear" or "first clear" (`payWord`).
- Not changed: "Back to Boop" keeps the player's zoom (the owner's words in section 8 of RANGE.md),
  so after six notches out Boop is a speck in his ring. No camera zoom that the player did not
  cause, so a hurt Boop that is hard to find is a matter of his look (contrast), not of the camera.

### 29.3 The pan proof's turn-backs under the card

`tests/e2e/range_pan_shots.py` failed on main d9b659d and on this branch alike: `tally_keys_look`,
about 100 turn-backs while A is held under the card. A probe of each frame showed the cause. In the
proof's run Boop bounced back off the door and still rolled under the card (his centre moved 0.4 m in
a second). The look came home with no turn-back. Then the follow went after the moving Boop, and
the proof counted the follow's move as a turn of the look. The camera samples now carry `look` (the
look holds the view), and after the run the proof's `smooth` judges only the look's own samples.

### 29.4 The proofs and the results (PC, RTX 4080 SUPER, other sessions running)

- tests/e2e/test_range_logic.mjs: `cardKeys`, `payWord`, `resumeLevel`. 68/68. The other client
  test files pass, except the Python codec test of test_protocol_js.mjs, which needs a `.venv` in
  the checkout (main fails it the same way in a worktree).
- tests/server/test_range.py: the chest pad comes first with $1 in the wallet. 34/34.
- tests/server/range_proof.py --part player --persona both: PROOF 1 ok, as on main (19 runs, 8.55
  min at 27 s a run, buy gaps ok). With the answer always first, it failed (buy gaps over 3).
- tests/e2e/range_pan_shots.py: PAN SHOTS PASS. New: `tally_space_home` (Space after a look away:
  the view comes home, the card stays, the stage stays, the card's keys read R and Enter while
  away). `tally_back_to_boop` now wants the Space key on the button.
- tests/e2e/range_shop_shots.py: SHOP SHOTS PASS. New: `resume` (play B's save opens stage 3).
- tests/e2e/range_page_proof.py --port 8817: PROOF 2 ok at 1280x720 and 1920x1080, zero console
  errors.
- I read the new pictures myself: `resume_s3`, `tally_space_before`, `tally_space_home`.
