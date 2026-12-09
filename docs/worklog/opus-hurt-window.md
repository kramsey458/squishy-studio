# Worklog: the hurt window (`window`)

The order: the core fantasy of the Range. The owner's words: "if i fail because boop breaks
something i should see and feel it", and "hit a target/break through a barrier with enough force
without killing boop or dismembering him ... too hard and he just dies. too weak and you dont reach
the target". So the "too hard" failure must happen at the barrier or at the landing, where the
player looks, not in the launcher. Measure it with the real sim, close the hole by data and gear
rules (no new sim physics), keep the economy's rules, and make a torn limb possible in normal play.

Result in short: on `origin/main` a too-hard pull hurt Boop after the launch on **1 of 16** stage
and kit rows. Each other too-hard pull knocked him out in the launcher. With two data rules (the
launch holds 1.25 times the limits, the bare head's limit is 25) it hurts him at the barrier or on
the landing on **6 of 16** rows, and on stage 4 with its own kit. With all the gear his arms are his
weakest parts, and a too-hard hit on the bricks tears an arm off. **Not closed: on stages 5 and 6 the
Heavy Coil's top pull clears with the stage's gear and with the mid kit.** There the too-hard band
comes only with a stronger coil (the top kit: a knock-out and torn arms).

## Method

- `tests/server/measure_hurt_window.py` (new): the real sim (the flight proofs' DirectRunner),
  Gummy, seed 7, each pull from 0.30 to 1.00 in steps of 0.05, a whole run on each stage. Each stage
  has its own launcher and aim. The Greenhouse has a spring under the glass at 12.5 m. The Viaduct
  uses the dive policy of `measure_field_kits.py`. It records:
  - the result;
  - the first part that gave out, how, where (in the launch, at the goal, after it, before it) and
    when;
  - the top share of each part's limit in the hits from 0.25 s after the plate stops;
  - the top share of the flight tear rule of each limb;
  - the limbs that tore;
  - the launcher's red zone on the gauge (`range_launch.launch_zone`).
- Kits: "free" (no buy; the Spring Cannon from stage 3), "mid" (Thick Band, Heavy Coil, Hard Hat,
  Foam Pads, Puffy Vest, Paper Wings), "stage" (the stage's own least kit, `tests["kit"]`), "top"
  (the top tier of each row).
- `python tests/server/measure_hurt_window.py --kits free,mid --workers 4` prints the table.

## Before (origin/main fbf0dd2), free and mid kits

| course | kit | clears | hurt after the launch | hurt in the launch | red zone from |
|---|---|---|---|---|---|
| s1 | free | 0.60-0.80 | - | 0.85-1.00 | 0.83 |
| s1 | mid | 0.45-0.85 | - | 0.90-1.00 | 0.88 |
| s2 | free | 0.60-0.80 | - | 0.85-1.00 | 0.82 |
| s2 | mid | 0.50-0.65 | - | 0.90-1.00 | 0.87 |
| s3 | free | 0.65-0.85 | - | 0.90-1.00 | 0.79 |
| s3 | mid | 0.45-0.85 | 0.90 ko head (beam) | 0.95-1.00 | 0.92 |
| s4 | free | - | - | 0.90-1.00 | 0.80 |
| s4 | mid | 0.65-0.90 | - | 0.95-1.00 | 0.93 |
| s5 | free | - | - | 0.90-1.00 | 0.82 |
| s5 | mid | 0.65-0.95 | - | 1.00 | 0.93 |
| s6 | free | - | - | 0.90-1.00 | 0.81 |
| s6 | mid | 0.90 | - | 0.95-1.00 | 0.93 |
| greenhouse | free | 0.60, 0.70-0.75 | - | 0.85-1.00 | 0.83 |
| greenhouse | mid | 0.50, 0.60 | - | 0.90-1.00 | 0.88 |
| viaduct | free | - | - | 0.90-1.00 | 0.78 |
| viaduct | mid | 0.85 | 0.75, 0.80 ko head (deck, a short dive) | 1.00 | 0.92 |

The hits at the barrier took 0.25 to 0.9 of a limit (mostly the head's) at the largest pull under
the red zone. The cannon's push on the hips is flat over the pull: 1.0 to 1.12 of the hip's limit.
So the red zone came first on each stage, and the barrier never got a too-fast arrival.

## The decisions

1. **The launch is gentle on the body** (`range_levels.LAUNCH_HOLD = 1.25`). In the launch's window
   each part holds 1.25 times its crush limit, and 1.25 times its stretch past 1. The window is the
   plate's push, then up to `range_world.LAUNCH_WINDOW_S = 0.25` s, or to his first touch of the
   ground or a piece after the crush window. Before, the limbs' whip 0.1 to 0.2 s after the plate
   stopped counted as a hit in flight. The gauge's red zone uses the same rule
   (`range_launch.launch_zone`), and `measure_launch_load.py` measures over the sim's own window.
   Why 1.25: it is the first round factor over the cannon's flat push (1.12). With it the cannon's
   zone leaves the gauge with each stage's own gear, and the Sling's zone starts at about 0.9 of the
   pull. A coil that is strong for the body's gear keeps its zone (the Super Coil with no chest
   pad: 0.6). The red zone stays a true warning and is not the place of every failure.
2. **The bare head's limit is 25 J/kg** (was 40). The stop at a wall comes through his head (the
   cannon fires him head first). The head leads the hits in 12 of the 16 rows. 25 is 40 / 1.6, so
   the Hard Hat gives the old bare limit back, and each helmet tier widens the band that he
   survives at the wall. With 40 the hold alone gives almost no wall failures (the wall shares of
   the table above stay under 1).
3. **The Viaduct's least kit is the kit of stage 6 with Paper Wings** (`range_flight.py`
   `tests["kit"]`). Its dive lands him hard on the deck before the wall. With the Heavy Coil and the
   Hard Hat it no longer clears. With the Crash Helmet and the Heavy Coil it cleared at 0.85 only,
   by 0.6 percent of the limit. With the stage-6 kit and wings it clears at 0.80, 0.85 and 0.95, and
   with the wings of tier 2 at 0.75 to 0.85 and 0.95. A player at stage 7 owns this kit, so it costs
   nothing new.
4. **The economy model holds stage 4 to its measured wall limit** (`range_economy.WALL_HURT`): with
   its own kit, 0.85 of the Heavy Coil knocks him out at the bricks and the clear launch is 0.80, so
   1.06 of the clear force. With their own kits, stages 3 and 5 clear at a full pull (1.25 of the
   clear launch), and stage 6 clears at 0.95 (over 1.18 of it). The model's limit there stays 1.2.
   The model's player never gets a try into 1.06 to 1.1 on stage 4, so no journey changes.

## After (this branch), free and mid kits

| course | kit | clears | hurt after the launch | hurt in the launch | red zone from |
|---|---|---|---|---|---|
| s1 | free | 0.60-0.90 | - | 0.95-1.00 | 0.91 |
| s1 | mid | 0.45-0.85 | 0.90-0.95 ko head (door, landing) | 1.00 | 0.96 |
| s2 | free | 0.60-0.80 | 0.85-0.90 ko head (end wall) | 0.95-1.00 | 0.90 |
| s2 | mid | 0.50-0.65 | - | 1.00 | 0.95 |
| s3 | free | 0.65-0.90 | 0.95-1.00 ko head (bell) | - | none |
| s3 | mid | 0.45-0.75 | 0.80-1.00 ko head (backstop, beam); arm_r torn at 0.95 and 1.00 | - | none |
| s4 | free | - | 0.95-1.00 ko head (bricks) | - | none |
| s4 | mid | 0.65-0.80 | 0.85-1.00 ko head (bricks) | - | none |
| s5 | free | 0.95-1.00 | 0.80-0.85 ko head (shutter) | - | none |
| s5 | mid | 0.65-0.85, 0.95-1.00 | 0.90 ko head (shutter) | - | none |
| s6 | free | - | 0.55 ko head (sill) | - | none |
| s6 | mid | 0.90-1.00 | 0.75 ko head (floor after a hit) | - | none |
| greenhouse | free | 0.60, 0.70-0.75 | - | 0.95-1.00 | 0.91 |
| greenhouse | mid | 0.50, 0.60 | 0.80 ko head (backstop) | 1.00 | 0.95 |
| viaduct | free | - (no reach) | - | - | none |
| viaduct | mid | - | 0.75-0.85, 1.00 ko head (deck) | - | none |

A pull over the clear band hurts him after the launch on 6 rows: s1 mid, s2 free, s3 free, s3 mid,
s4 mid, greenhouse mid (before: s3 mid only). Stage 4 with the free kit fails at the bricks but has
no clear. The Sling's top stays in its red zone on 3 rows (s1 free, s2 mid, greenhouse free). On s5
and s6 (free and mid) the failures are under the clear band, or none: the Heavy Coil's top pull
clears there. The Viaduct needs the stage-6 kit (decision 3).

The stage's own least kit:

| course | clears | hurt after the launch | hurt in the launch | red zone from |
|---|---|---|---|---|
| s1 | 0.60-0.90 | - | 0.95-1.00 | 0.91 |
| s2 | 0.60-0.80 | - | 0.95-1.00 | 0.90 |
| s3 | 0.65-1.00 | - | - | none |
| s4 | 0.65-0.80 | 0.85-1.00 ko head (bricks) | - | none |
| s5 | 0.65-1.00 | - | - | none |
| s6 | 0.75-0.95 | - (1.00 weak) | - | none |
| greenhouse | 0.60, 0.70-0.75 | - | 0.95-1.00 | 0.91 |
| viaduct | 0.80-0.85, 0.95 | 0.55-0.65 ko head (deck, arms torn at 0.55); 0.90, 1.00 ko head | - | none |

All the kit (the top tier of each row), the later stages:

| course | clears | hurt after the launch |
|---|---|---|
| s4 | 0.50-0.80 | 0.85 pop arm_l (both arms torn), 0.90 pop arm_r (only it torn), 0.95-1.00 ko head (an arm torn), all at the bricks |
| s5 | 0.45-0.75 | 0.80-1.00 ko head before the shutter, both arms torn |
| s6 | 0.60, 0.70-0.75, 0.85-0.95 | 1.00 pop arm_r at the wall |
| viaduct | 0.65-0.90, 1.00 | 0.50, 0.95 ko head on the deck, both arms torn |

## A torn limb in normal play

- The arms have no gear. With the Dome Helmet (80 J/kg) the head outlasts them, and a too-hard hit
  on the bricks tears an arm off: stage 4 at 0.85 and 0.90 of the Comet Coil, stage 6 at 1.00.
- With the mid kit an arm tears at stage 3's steel beam (0.95 and 1.00, after the head gives).
- With the stage kits and the mid kit on bricks and timber the head gives first, and no limb tears:
  the arm-tear rule (`range_hurt.eval_flight_limb_impact`) stays over every clear run (its top share
  in a clear is 0.85). I did not lower it, because it would tear limbs in clear runs.
- The red zone of a strong launcher with bare legs still tears both legs in the launch (the Super
  Coil on stage 3 with no kneepads).

## The economy (tests/server/range_economy.py)

All 19 economy tests pass, the rule "no buy makes the next try worse" too. Runs for each buy on the
track: new 2.18, average 1.82, no growth 2.09; with the Greenhouse: 2.25, 1.73, 2.17 (the rule:
1.67 to 2.86). Before decision 3 the average player with the Greenhouse bought each 1.64 runs: the
gentle launch removes knock-outs in the launcher. The Viaduct's kit (decision 3) brings it back to
1.73.

The rule of a buy changed its case: the Super Coil at the play-through's pull (0.8 on stage 5 with
the Puffy Vest) now leaves him whole, and the card offers it first. One tier up, the Comet Coil puts
the same pull in the red zone of his legs, and the card holds it back for the kneepads.

## Tests that changed, and why

- `test_range_economy.py`: the rule of a buy (the Comet Coil, above).
- `test_range_launch.py`: the red zone's edge cases are kits that still have a zone (a strong coil
  with light gear); the card's launcher rule uses the Comet Coil (held by the kneepads, then by the
  chest pad).
- `test_range.py`: the card offers the Heavy Coil first on stage 3, also with a pull in its red
  zone: its whole launch is faster than the Spring Cannon's top.
- `test_range_hit.py`: "a full pull fails on every stage" is now "a too-hard pull fails", with
  measured cases: in the Sling's red zone on stages 1 and 2, in flight on stages 3 to 6. The Viaduct's
  reliable grid starts at 0.80 on Gummy (0.75 knocks him out on the bricks or on the landing after
  them). Stage 6 without the Spring Guards tears a leg at 0.90 (in the zone that starts at 0.85).
- `test_range_hurt.py`: the scripted cases. The launch leg tear is the Super Coil with bare legs on
  stage 3. The arm that tears alone at the bricks is the top kit with the Comet Coil at 0.80. The
  limp torso wears the Hard Hat (with a bare head the limp landing also knocks the head out). The
  broken leg on a landing is stage 3 at 0.62, -5 deg. The old case (stage 5) broke the leg 0.2 s
  after the plate stopped: the launch's own whip, which the window now holds.
- `test_toybox.py`: the rocket test wears the Hard Hat (a bare head that breaks the bricks is
  knocked out).
- `range_flight_proof.py`: "a full pull hurts" is now "a failure in the launch only inside the red
  zone". The Viaduct proof's kit wears the top helmet: with helmet 2 a hit on the bricks at about
  21 m/s knocks him out, and this proof tests the flight.
- `tests/e2e/range_hurt_shots.py`: the same cases, a new `wall_ko` scenario, and `--only`.

## Real GPU (RTX 4080 SUPER, Chrome with ANGLE D3D11, 1920x1080, the Range through the Room)

`python tests/e2e/range_hurt_shots.py --only wall_ko,arm_tear_barrier`. Both scenarios gave
the same result on the page as in the tests (`wall_ko`: ko head crush; `arm_tear_barrier`: pop
arm_r tear, one detached limb). No page errors. What I saw:
- At the hit: Boop goes through the flying bricks with a red burst and a red spray behind him. The
  failure is at the wall, in view.
- At rest: red splats on the deck up to the backstop, a ring on Boop. At the 10 m play view the
  torn arm is a small piece and hard to see. In the knock-out shot a brick hides most of Boop at
  rest.

## perf_check

`python tests/e2e/perf_check.py`, one run (3440x1249, 164 Hz, the owner away). **One gate fails:
the Range's opening, p95 frame 12.0 ms = 1.97 screen frames (gate 1.5)**, with 4 long tasks. Each
other window passes. The Viaduct flight runs at 0.953 of real time (cruise 0.998, the launch's
lowest second 0.78), the Field flight at 0.942 (cruise 0.997, launch 0.71), and stage 1's flight at
0.959. A cold load takes 4.61 s and a warm load 3.22 s. This branch changes no client code and no
work in a frame. The Range's opening reads the same launch zones as before (one more multiply).
I did not run main again on this PC (one run was the order), so it is not proved that main passes
this gate today.

## Tests

`pytest tests/server`: 383 passed, 2 skipped, 2 failed. The 2 failures are in the play room and fail
on `origin/main` with the same numbers (run on the same PC on the same day):
`test_recovery.py::test_material_recovery_after_full_charge_bowling_and_flat_drops` (Rubber
recovers in 1.833 s, the limit is 1.5) and `test_soak.py::test_free_mode_memory_soak` (34 rounds,
the floor is 50). This branch does not touch the play room.

## Not proved

- Stages 5 and 6: with the stage's gear and the mid kit the Heavy Coil's top pull clears, so the
  too-hard band there needs a stronger coil.
- The economy model has no wall failure except stage 4's limit. A real player who keeps his pull
  after a coil buy can be knocked out at a wall. The model's player adjusts his force.
- That the torn arm and the knocked-out pose read clearly at the play view (the look session owns
  `range_look`).
- Other materials: the tables are Gummy only. The tests check Jelly, Rubber and Dough as before.
- That main passes the perf gate of the Range's opening on this PC today (above).
- The helmet's tier changes the flight (also on main: on the Viaduct the top helmet tears an arm
  where helmet 2 clears). I did not study why.
