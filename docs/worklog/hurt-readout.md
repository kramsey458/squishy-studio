# The run card's read-out: what was hurt, where and why (2026-12-09)

## The ask

The owner: "if things fail boop gets hurt it should be VERY clear and obvious whats happening".
Then, in the same task: "just have it be a info panel the player can determine how to proceed
with the info". So the read-out is an info panel. It shows facts and gives no advice. The player
picks his own way.

## What the player sees

The panel sits on the run card, under the card's line. The card shows after the run's end. After a
hurt run it shows after Boop's own sign of the failure (the 1.2 s tumble, `rg-wait`). The failure
is seen on Boop first. The panel adds to that and does not replace it.

- **A hurt run** (a knock-out, a broken or torn limb):
  - A figure of Boop from the front. Each part has the colour of its load: fine (cream), bruised
    (yellow, from 50 % of its limit), near its limit (orange, from 75 %), hurt (red). These are the
    game's own steps: the part warms from 0.5, and the gear sparks from 0.75 (`LOAD_STEPS`). A
    knocked-out Boop has crossed eyes and a crack on the part. A broken limb bends the wrong way.
    A torn limb lies apart from his body, and a dashed line shows where it was. The gear that he
    wore is on him in slate: a colour on his body is always its load. A key of the four colours is under
    him.
  - A row for each part that gave out, then for each part that came near its limit (at most three).
    Each row has a number. The same number is on the part in the figure and on the course strip.
    Each row shows:
    - the part and its state ("Head knocked out", "Right arm torn off", "Both legs torn off": a
      pair with the same state and cause is one row);
    - a picture of what it hit and its name: a slab of the surface's material, turned as he met it,
      with an arrow for his way in (the bricks, the floor, the glass...). The launcher's push has
      the launcher's picture. A limb that his own motion pulled long has a stretch picture.
    - his speed into it (m/s), and the pose that he held ("in Spread") when the hit was in flight;
    - the load against the part's limit: a bar to 150 %, a mark at the limit, and the percent;
    - the part's cover as a fact: the tier's picture and name ("Hard Hat on"), "No chest pad", or
      "Nothing on the arms".
  - A strip of the course from the side: the stage's pieces in their material, the goal in its
    paint, the toys, his path, where he stopped, and the numbered marks.
- **A miss** (no hurt): the strip, with the fact of the miss at the goal: "1.0 m short" (a bracket
  from his farthest point to the goal's face), "over it", "under it", "hit above it", or "49% of
  the force". A part that came near its limit also gets the figure and its row.
- **A clean clear:** nothing. A clear with a part near its limit shows only the small figure.

Rules kept: no text and no number over the play space (all of it is on the card); no new sound; no
camera change; desktop only (the card is 400 px wide with rows, 340 px without); nothing names a
release timing.

The card's other parts did not change. The card's line still gives its cause line, and the shop
offer still shows. Some of these lines read as advice ("Pull less, or wear a chest pad."). Existing
tests assert them, so this task did not change them. They are a decision for the owner.

## Why this design

- The figure answers WHAT at one look: the colour of a part is the same in the play (Boop's parts
  warm with the load) and on the card.
- A picture comes first in each row, then a few words. The surface's picture is turned as he met
  it, so "head first into a wall" and "flat on the floor" look different with no words.
- The bar's limit mark turns "122 %" into a picture: over the line is a hurt.
- The cover is a fact of the part, next to its load. The player sees "122 %, Hard Hat on" and
  decides for himself.
- The numbers tie the three pictures together: the part, the row and the place on the course.
- A miss gets the same care as a hurt: the gap in metres, or where he went past the goal.

## What the panel reads

One record, made on the server: `SCENE.range.last_run.hurt` (`server/range_readout.py`, the class
`HurtLog`). `RangeWorld` feeds it in each tick of a run. It only reads: no number of a run changes.

| Field | What it is | From |
|---|---|---|
| `parts[p].share` | the largest share of the part's limit while he was whole, or the share at which it gave out | the crush and tear shares of `RangeWorld._body_tick` (the limit in force then: the gear, the launch's hold) |
| `parts[p].how`, `.state` | "crush" or "tear"; "ko", "broken", "torn" or "" | the same tick as `run.gave`, `gave_how` |
| `hits[]` | the parts that gave out (the part that the run names first), then the whole parts from 50 % by share; at most 3 | |
| `hits[].by` | what caused the load: a room plane (floor, ceiling, wall, side), a piece (`key`, `piece`, `mat`, `toy`, `goal`), the broken pieces, the launcher (`key`), a stretch | the solver's contacts of the last 5 ticks near the part (`ToyBackend._last_tick_force_samples`, weighted by impulse and nearness to `RangeWorld._hit_at`); in the launch window the launcher |
| `hits[].at`, `.n` | the contact's place (rig m) and the surface's push on him | the same contact |
| `hits[].speed_mps` | his speed at the hit: the fastest of the last 8 ticks | the run's centre velocity; the launch's speed for the launcher |
| `hits[].when`, `.t`, `.pose` | launch or flight, the run's time, the pose held | the launch window, `spread`, `acts.level` |
| `cover[p]` | the kit row, tier, tier name and factor of the part's gear (None for the arms) | `kit_tiers`, `range_progress.tier_name`, `RangeWorld.gear` |
| `path`, `stop`, `front_x` | his centre each 3 ticks, where he stopped, the farthest x of his body (rig m) | the run's centre and body |

The page also reads the stage's row of `HELLO.range` (size, launch point, pieces) and the toys of
`SCENE.range.toybox`. The goal's facts of a miss come from `last_run.goals`, `why`, `passed` and
`piece`.

`docs/PROTOCOL.md` section 10.2 has `last_run`. The new field `hurt` is additive. This task did not
edit `docs/PROTOCOL.md`.

## Files

- `server/range_readout.py`: the record (new).
- `server/range_world.py`: the calls that feed it, `_cover`, `_pose_now`, `_hurt_place`, `_far_band`,
  and `last_run["hurt"]`.
- `client/src/hurt_readout.js`: the panel's model, with no DOM (new).
- `client/src/hurt_readout_view.js`: the figure, the surface pictures, the strip, the rows, the CSS
  (new).
- `client/src/range_mode.js`: the panel on the card, the card's width, `getState().card.readout`.
- `tests/server/test_range_readout.py`, `tests/e2e/test_hurt_readout.mjs`,
  `tests/server/record_hurt_readout.py` (writes `tests/e2e/fixtures/hurt_readout_runs.json`),
  `tests/e2e/hurt_readout_shots.py` (the real-GPU pictures).

## Tests

- `tests/server/test_range_readout.py` (25 tests) launches Boop for real and checks the record
  against the run's own numbers: the share of the part that gave out is `last_run.part_share`; each
  whole part's share is at most the run's largest crush or tear share, and equal to it (to its
  0.01 step) when nothing gave out; the cover is the kit and its factor is the one of the run's
  limits; a knock-out at the launch names the sling at the launch's speed; a knock-out at the
  bricks names the bricks, a push along -x and a speed under the launch's; the legs torn at the
  launch name the cannon, and the part that the run names comes first; the path reaches the run's
  distance; a short miss stops at its distance, with the body's front short of the door. Also
  `describe_party` for each kind of party.
- `tests/e2e/test_hurt_readout.mjs` (17 tests) reads real runs (the fixture) and checks the panel
  against the record: each part's band, each row's part, share, percent, speed, state and bar, the
  surface and cover words, the miss's gap (the goal's face less his farthest point) and its label,
  the strip's path and stop, the clean clear, and that the panel's words give no advice.

The results of the full suites and the pictures are at the end of this file.

# The speed and hit meters (2026-12-09, the same task)

## The ask

The owner, while he played: "need some way to see speed and force/impact on the UI. 22m/s means
nothing if i have no way of discerning it". So the page shows his speed and the force of each hit
against marks that mean something on this stage.

## What the player sees

Two thin bars in the top band, right of the aim's read-out. They are never over the play space or
over Boop. Both bars use ONE scale of speed, so a mark stands at the same place on both.

- **The speed bar** (speed lines icon). While he aims: the launch's speed of the pull, as a light
  fill. In flight: his speed now. After the run: his top speed.
- **The hit bar** (burst icon). At each hit that matters, the bar jumps to the hit's force. It holds
  for 1.4 s, then goes down in 0.6 s. A softer hit during the hold does not take the place of a
  harder one (the landing just after a wall hit). A thin tick keeps the run's hardest hit while he
  flies.
- **The marks.** Green: what breaks the stage's next goal (on the hit bar: the need of the goal that
  he hit). Red: where a hit starts to hurt him, with his gear (on the hit bar: what the struck part
  could take in that hit).
- **The colour.** The fill is chalk. It is green when the hit broke the goal, and red when the hit
  hurt him (or when his speed is past the red mark). A hit with the force but no break stays chalk
  (a knocked-out Boop breaks nothing).
- **The number** stands small at the end of each bar: "23 m/s", "3.2 kN". Units appear only there.
- **The run card** has the same two bars under the read-out: the run's top speed and the hit that
  decided the run, with the same marks. That hit is the hardest hit that hurt him; else the hardest
  hit on a goal; else the hardest hit. A landing after the door can be harder than the door's hit,
  and the card must not show it against the door's need.

The meters show in the Range and on the Far Field (no goal there: only the red mark). The room
has no meters: its server keeps no load of a part (only `RangeWorld` does). Its marks would be the
bare ones only. This is left for a next step.

Speed is already felt in flight: `client/src/range_flight_view.js` draws slipstream streaks around
Boop that grow with his speed. This task added nothing to them.

## Where the numbers come from

All marks are numbers of the server (`server/range_meters.py`). The page has no formula of its own.

- **The table** `server/range_impact_load.json`. `tests/server/measure_impact_load.py` measures it
  with the real sim. For each preset and speed (4 to 34 m/s), Boop hits a rigid steel wall four
  ways: head height near, low, high, and after a long flight. The table keeps the median force and
  the top crush and tear of each part. Three rows had no clean hit (a part gave out in the launch).
- **A hit's force** is the goals' own measure (`range_pieces.py`): the impulse of the last 0.10 s
  over 1/30 s. On a goal the meter shows the goal's own `best_n`, so "enough to break it" is the
  game's own rule.
- **The red speed mark** is the first speed in the table where a part's load reaches its limit (the
  kit's limits, and the tear limits). With the Hard Hat it is 18.3 m/s (head). Bare it is 12.9 m/s.
- **The green speed mark** is the speed whose wall hit gives the goal's need: 15.3 m/s for the
  bricks (3000 N), 5.9 m/s for the door (1200 N).
- **The red hit mark** is `force / share ** (1 / LOAD_EXP)`. `share` is the struck part's load over
  its limit in that hit (the game's own hurt rule). `LOAD_EXP` (1.38) is how a part's load grows with
  the force (the table's median log-log slope). So the fill passes the red mark exactly when the
  share passes 1: when the hit hurt him.
- **The struck part** is the part that the hit put nearest to its limit. A part that gave out before
  the hit does not count. The loads of a tick go to the hit with the most impulse in the last 0.06 s
  (the crush is a mean of 3 ticks).
- **The hits that show:** 600 N or more, or a part at 50 % of its limit, or a goal hit with 15 % of
  its need. A landing roll does not show.

## Fields added

| Field | What it is |
|---|---|
| `SCENE.range.meters.marks` | `hurt_mps`, `hurt_part`, `bare_mps`, `bare_part`, `goal`, `need_n`, `break_mps`, and the table's `v` and `force_n` |
| `SCENE.range.meters.hit` | the newest hit: `n`, `t`, `force_n`, `need_n`, `broke`, `kind`, `key`, `part`, `share`, `lim_n` |
| `last_run.meters` | `top_speed_mps`, `hit` (the hit that decided the run: `HitMeter.run_hit`), `marks` (as at the run's start) |

The server reads: the crush and tear shares of `_body_tick`, `gave` and `gave_share`, the solver's
force samples, each goal's `best_n`, `need_n` and `met`, the kit's limits, and `top_speed_mps`.

## Files

- `server/range_meters.py` (new): the table's functions, the marks, `HitMeter`.
- `server/range_impact_load.json` (new): the measured table.
- `server/range_world.py`: `meter_marks`, `_goal_of_party`, the hit meter's feed, `scene()["meters"]`,
  `last_run["meters"]`.
- `client/src/range_meters.js` (new): the bars' model (no DOM) and view.
- `client/src/range_mode.js`: the meters in the top band; `getState().meters`, `meterHit`.
- `client/src/hurt_readout_view.js`: the card's two bars.
- `tests/server/measure_impact_load.py` (writes the table), `tests/server/test_range_meters.py`,
  `tests/e2e/test_range_meters.mjs`.

## Tests

- `tests/server/test_range_meters.py` (22 tests): the table's functions (the force and the speed are
  inverse, the red mark reads the table, the red hit mark crosses at a share of 1); the scene's marks
  are the kit's and the goal's; a probe hit in the real sim gives the table's force (10 %); a bare
  hit at 0.8 times the red mark does not hurt the head and one at 1.2 times does; on real runs a goal
  hit shows the goal's own force and need, and breaks when the goal breaks; a hit that hurt him
  names the part that gave out, at its share, past its red mark; a soft run stays under it; the
  run's meters are its top speed and the hit that decided it (the door's hit, not the harder
  landing after it).
- `tests/e2e/test_range_meters.mjs` (11 tests): the page's table is the server's; the speed bar's
  marks; the green and red marks stand at the same place on both bars; the hit bar's fill passes the
  red mark exactly when the share is 1 or more; the colours; the card's hit; the fade; a softer hit
  does not take the place of a harder one; no green mark with no goal; the force's text.

If the body or the solver changes (branches `body-2c`, `acts-3`), the probe tests can fail. Then run
`python tests/server/measure_impact_load.py` again. It writes a new table.

# Results (2026-12-09)

## The pictures

Real GPU (NVIDIA RTX 4080 SUPER, ANGLE D3D11), a headed Chrome, 1920 x 1080, the web preview
built from this branch. 0 page errors. `tests/e2e/hurt_readout_shots.py` takes them. They are in
the local lab folder `.local/lab/hurt-readout/` (not tracked).

- The cards: `1_hurt_broken_leg`, `2_knock_out_wall`, `3_torn_arm`, `4_miss_short`, `5_clear_door`,
  `6_slow_soft`, `7_far_field` (each with `_card.png`).
- The meters (each with `_band.png`, cut from the same picture):
  - `meter_0_aim_fast`: the aim at the bricks, 90 % pull: 23 m/s, a light red fill past both marks.
  - `meter_0_aim_slow`: the aim at the door: 8 m/s, a light green fill past the door's mark.
  - `meter_1_slow_flight`: 7 m/s in flight, green (past the door's 5.9 m/s), far under red.
  - `meter_2_fast_flight`: 20 m/s in flight, red (past the Hard Hat's 18.3 m/s).
  - `meter_3_hit_breaks`: the door breaks: 1.2 kN, green, under his red mark.
  - `meter_4_hit_hurts`: the bricks knock him out: 3.3 kN, red, past his mark (2.8 kN) and the
    bricks' need (3 kN).
  - `meter_5_soft_hit`: a soft door hit: 575 N, chalk, under the door's mark (1.2 kN).
  - `meter_6_far_field`: the Far Field: the meters sit left of its distance read-out, with only
    the red mark (no goal there).

I looked at each picture. The first round showed three faults, fixed before the second round:
with no goal the green mark stood at 0 (a null read as 0); a landing 0.4 s after the wall hit took
the wall hit's place on the bar; the card showed a harder landing against the door's need. The
first flight picture was in the launch's push (15 m/s): the script now waits for the speed.

GPU check before the pictures: 3 % use, no game process (only the Steam client).

## The suites

On the final code, measured:

- `pytest tests/server` (the soak deselected): 506 passed, 11 skipped, 1 failed. The failure is
  `test_room_build.py::test_thirty_pieces_around_boop_keep_the_tick_inside_the_frame` (tick p95
  28.7 ms, the gate is 11 ms). A game (Battlefield 6) started on this PC during the suite: the GPU
  was at 83 to 97 %. Timing under a game's load is not valid. The room's tick does not run this
  task's code (`RangeWorld.tick_end` returns when the Range is off). The same test passed in the
  full run before the meters (485 passed). It must be run again with no game.
- `node --test tests/e2e/*.mjs` (no perf_server): 411 of 413 passed. Two failed:
  - "Python reference codec unpacks JS-encoded INPUT and COMMAND": it fails on main too (it needs
    a `.venv` in the checkout).
  - "Paper 17: per-frame CPU update ... stays under 1 ms": 1706 ms, under the same game's load. It
    passed in the full run before the game (409 of 410, only the codec test failed). This task
    did not change its files.
- This task's own tests: 22 + 25 server tests and 11 + 17 page tests, all passed.

# Second pass (2026-12-09): bigger meters, and no advice in the headline

## The meters

The first meters were 150 x 7 px, with thin marks that had no meaning on them. The owner could
still not tell what 22 m/s means. Now:

- The two bars are 320 x 20 px, side by side in a row of their own in the top band, under the
  strip. The band keeps this row while the Range is on, so the frames do not jump when the meters
  show or hide. They are never over the play space.
- Each mark has a round picture over it. The green mark shows the goal that it breaks (bricks,
  glass, the cardboard door, the timber, the shutter's planks, the bell's target, a drum). The red
  mark shows Boop knocked out (crossed eyes). Two close marks push their pictures apart.
- The fill's colour comes from where it stands: plain under the green mark, green past it, red
  past the red mark. On the hit bar this is now by position too (before: green only on a break).
- The bars have a speedometer and a burst against a wall at their left. The number is 15 px.
- The card's two bars have the same look.

## The headline

The card's headline gave advice. The owner decided that the card is an info panel. The headline
now states what happened (`hurtHeadline` in `client/src/hurt_readout.js`, from `last_run.hurt`).
The miss lines were already statements and did not change. The shop row did not change.

| Old line (advice) | New line (a statement) |
|---|---|
| "Pull less, or wear a helmet." / "... a better helmet." | "Knocked out on the bricks." (the part and what it hit) |
| "Pull less, or wear a chest pad." / "... a better chest pad." | "Knocked out at the launch." |
| "Pull less, or wear kneepads." / "... better kneepads." | "Left leg broken on the floor.", "Both legs torn off at the launch." |
| "Pull less." | "Right arm torn off on the bricks." |
| "Aim cleaner, or pull less." | "Knocked out on the bricks." |
| "Hold Space to spread before impact, or wear a helmet." (and "..., or pull less.") | "Knocked out on the ground." (the Far Field's band) |
| "Flare before impact, or pick more armor in the Loadout." / "Pull less, or pick more armor in the Loadout." | the same statements |
| "... A firmer material holds together." (after a tear) | removed |

With no record (old data), the line names the part and "at the launch" from `last_run.part` and
`why`: "Knocked out.", "Left arm torn off at the launch."

Tests changed by this order: `tests/e2e/test_range_hit.mjs` (the two tests of the advice on
stages and courses became tests of the statements and of no advice) and
`tests/e2e/test_range_logic.mjs` (the card's one line, and the tear's line with no material
advice). `server/range_progress.py` and `docs/RANGE.md` quoted the old line as the reason for the
shop's order: they now name the read-out.

## The pictures of the second pass

A game ran on the GPU (98 %). So the pictures of this pass are headless, rendered in software
(SwiftShader on the CPU, `--software`). Their light and shading can differ from the real GPU. The
layout, the bars and the marks are the same. They are in `.local/lab/hurt-readout/pass2-software/`.
