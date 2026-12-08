# The toy box (branch `toybox`)

The owner approved two ideas on 2026-12-08:

1. The toy box is the launch kit: one inventory of toys that work in the play room and on the Range.
2. The player builds the launch: before a run he puts toys from the box on the course, then he pulls.

His words: "increasingly absurd ways to keep boop alive while smashign through objects and completing
level objectives". His rule: high value, high impact changes first.

Homes:

- `server/toybox.py`: the toys (data), the placing rules of each stage, the build of each stage.
- `server/range_world.py`: builds the placed toys into the stage (`_toy_rows`, `_toy_command`).
- `client/src/toybox_logic.js`: the same rules in the page (pure). `client/src/toybox.js`: the tray
  and the pointer. `client/src/toybox_view.js`: the toys in 3D.
- The Toys shelves of the Shop: `TOY_TIERS` in `server/toybox.py` (the prices), `toys` in
  `server/range_progress.py` (what the player owns), the class "Toys" in `client/src/range_shop.js`.
- Tests: `tests/server/test_toybox.py`, `tests/e2e/test_toybox.mjs`. Pictures: `tests/e2e/toybox_shots.py`.
- The wire: docs/PROTOCOL.md section 10.8.

## Part 1: place pieces on a course

What a player sees: at the launcher a small tray "Toy box" at the bottom left holds a Fan, a Bounce
pad and a Mattress, each with how many are left and the spots of the stage as dots. A click on a toy
makes a chalk ghost of it follow the pointer on the course. Where it may not stand, the ghost is red
and red strips on the lane show each place where no toy may stand. A click puts it down (a soft,
low knock). A drag moves a placed toy. A drop on the tray or a right click takes it back. The pan,
the wheel and the keys work while a toy is held. The pull is as before. The build stays for Again
and for each return to the stage.

Decisions:

- **A toy is a piece of the stage, not a new physics path.** A fan is a column of rising air (the
  `wind_at` hook of the Viaduct's fan). A pad is a pad of the stage's piece space. A mattress is the
  stage's foam (a rigid core under a soft shell). So the crush and the tear measure a toy's hit as
  they measure any hit, and a pad's whole-body kick is no hit (as before). The sim's contact search,
  substeps and hand-off are not touched (branch `perf2`).
- **The toy fan has a full core.** With the course fan's profile (`(1 - r^2)` across, fading over
  its height) a fan 2.8 m wide lifted a tucked Boop by 0.2 m: no reader sees that. A toy fan has a
  flat core with a soft edge, strong to half its height (`flat` in the fan's params). The Viaduct's
  and the Field's fans do not change.. At 75 m/s: a tucked pass rises about 2 m, a spread pass
  soars over a 6.5 m wall. Tucked against spread is a skill: the owner's "calibrate force".
- **A toy pad throws along its face from each side.** A kicker that slopes down toward the goal
  shows where it throws. In the first test a lob hit its tall end and the pad threw Boop back to
  the launcher. Now a toy pad kicks along its face normal wherever he touches it
  (`PieceSpace._pad_kick`, for each pad with `params.toy`): the shape never lies. The stage pads
  and the room builder's pads keep their own contact normal.
- **Floor only, x only.** A toy stands on the floor in the middle of the lane. The player sets one
  number (where), with one gesture. Height, angle and power are not in part 1: fewer modes over
  more hints (the owner's zero-confusion rule).
- **The placing rules come from the stage's own pieces.** No toy in the launcher (rig x -3 to 1.6),
  on the floor of a barrier, a target or a wall that stands on the floor (with 0.35 m free on each
  side), on a stage pad or mat, or past the stage's end. A piece whose low end is over 1.2 m (a
  ceiling, a lintel, a high glass) does not block: a toy may stand under it. `STAGE_BUILD` gives the
  spots of each stage (2 on stages 1 to 5, 3 on stage 6 and the Viaduct, 0 on the endless Field,
  which builds its course as he flies). A new stage needs no new rule.
- **The count of a toy is the limit in each place.** The box says "Fan x2": each stage's build can
  use two fans, and the room can too. A toy put in the room does not leave the Range short. The
  progression (branch `prog`) sets the counts and the prices later (`count`, `price_cents`).
- **The build belongs to the stage.** Each stage keeps its own build (server state, by stage key).
  Again keeps it, a return to the stage brings it back. It is not in the browser's save yet: a
  reload empties the builds. Recorded, not done: it is a small add when the owner asks.
- **Text only in the tray.** The tray is interface: names, what each toy does in three words, how
  many are left and one hint line. Over the play space there is no text and no number: the ghost,
  the red strips, the fan's rising ribbons and the pad's slope say it.
- **The toy fan has a body of its own.** The course fan's dress (three tall drums and two masts)
  read as a wall at this size in the first pictures. The toy fan is a flush grate in the blue frame
  of lift with one low blower behind the lane. Its ribbons show the reach of its air.
- **The mattress is drawn 6 cm under its soft face and not as deep as the lane.** In the first
  pictures its front edge hid Boop when he lay on it.

Measured (tests/server/test_toybox.py, stage 4, a sling lob of 0.35 at 40 deg that lands at 6.5 m):
the fan at 5.5 m lifts him 1 m or more over his first top and carries him to the wall. The pad at
6.3 m throws him on to the wall and never back. The mattress at 6.5 m stops him on it, and his legs'
crush share is lower than on the bare floor. Two runs of the same build and pull give the same path
to the bit.

Pictures (real GPU, real mouse, 1920x1080): `python tests/e2e/toybox_shots.py`.

Not proved in part 1: the reload of a build (not saved), a toy under a stage's ceiling (the fan's
air passes through planks: the stand-in's air does not know the pieces), the phone.

## Part 2: the same tray in the play room

The room's build bar gets a TOYS group: the fan, the bounce pad and the mattress with the same
icons, names and counts as the Range tray. A click on a toy, then a click on the floor puts it
there. A drag moves it along the floor. A right click takes it back to the box. Boop plays on them
as on any room piece.

Decisions:

- **A room toy is a room piece with `params.toy`.** The room builder already has a fan (a jet) and
  a pad. The toy fan and the toy pad are those pieces with fixed numbers. The mattress is the stage
  foam (a core under a soft shell, `range_pieces.foam_shell`), now run for the room's pieces too
  (one call in `toy_backend.py`, before the room's contacts). No new contact code.
- **Half size in the room.** The first room is 2.4 m wide and 1.5 m high. The Range toys (a 2.8 m
  fan, a 2.4 m mattress) do not fit. Each room toy is the Range toy at `ROOM_SCALE` 0.5, with the
  same body and look (`ToyboxView.roomBody`). Boop keeps his size, so the toys read as toys.
- **Floor only, x only, as on the Range.** A toy has no handles: no angle, no size, no power. The
  room builder's own pieces keep all of those. The two sets do not mix modes.
- **A room pad throws toward the middle of the room.** The room has no goal side. A pad that throws
  into the near wall is a dead toy. So a pad on the left half throws to the right, and on the right
  half to the left. Its slope shows the side, and the ghost shows the side before the click.
- **One inventory.** The room takes up to the owned count of each toy, the same count as each stage
  (`SCENE.room.toys`: owned and used). A toy in the room does not use up a stage's toys. When the
  room holds all of one toy, the tile shows x0 and a click on the floor gives one hint line in the
  tool hint (not over the play space).
- **The save keeps the toys.** The room's browser save keeps `params.toy`. A restore stands each
  toy on the floor again, up to the owned count.
- **The fan's ghost air is faint.** In the first pictures the ghost painted the fan's air as a solid
  blue curtain. The ghost now paints the body and leaves the air at 8 % opacity.

Measured (tests/server/test_toybox.py, room 2.4 to 4.8 m wide): over the fan Boop floats about 1 m
up and stays over it. Dropped on a pad at the left, he flies up 1.3 m or more and into the room.
A hard drop (6 m/s from 2.8 m) squashes him flat on the floor (centre 3 cm up). On the mattress
his centre stays 26 cm or more up.

Pictures (real GPU, real mouse, 1920x1080): `python tests/e2e/toybox_room_shots.py`.

Speed (`perf_check.py --toys`, built preview, RTX 4080 SUPER): a toy put down costs no frame over
24 ms. In the room, the worker's tick with a fan and a mattress costs about the same as with a
plain fan and plank (about 9 ms at 5 substeps). But the mattress, put down into Boop's feet, gave a
tick spike. The worker then goes to its 45 Hz tier, and its rule to come back (5.5 ms a tick) does
not hold while Boop floats on the fan. In 2 of 5 runs, the drawn Boop then held still in 10 to 13 %
of his moving frames during a throw (the gate is 10 %, a room with no toys gives 3 %). Not a
freeze. The worker's tiers belong to branch `perf2`: recorded for it, not changed here.

Not proved in part 2: a toy in a room smaller than the toy (the server refuses it), the sound of a
mattress hit (its kind is not in the room's sound table: it sounds as a wall).

## Part 3: the spring, the balloons and the rocket

Three more toys, in the Range and in the room, from the same box and the same counts.

- **The spring** (a course toy, 2 in the box). A flat steel plate with an orange deck on two fat
  coils. It is a flat `pad` row with `params.kick` 13 m/s (room: 8 m/s): it kicks Boop straight up
  at that speed, or faster when he comes in fast. Use: it throws him up and over a high wall. Its
  failure: he goes up 8 m or more and comes down hard (on stage 4 his head crush was 0.69 at the
  landing). A mattress where he lands is the answer.
- **The balloons** (a body toy, 1 in the box). Five balloons in the blue of lift, on strings from
  his right hand. For 3 s they carry his weight and pull his climb speed to 1.6 m/s, then they pop
  into shreds and he falls. 40 % of the pull is on his arm: the arm stretches up and he hangs
  from it. Use: a fast throw goes flat, slow and far. Its failure: a long float puts him high when
  they pop, or they pop over the wrong place.
- **The rocket** (a body toy, 1 in the box). A cream tube with oxide bands and steel fins on his
  back. The player lights it with the F key in the air: a burn of 0.7 s at 32 m/s², along his body
  from the pelvis to the head. Use: a late push through a wall. Its failure: fired while his head
  points down or forward and low, it drives him into the floor.

Decisions:

- **The balloons pull a climb speed, not a fixed lift.** The first rule (a lift of 1.12 times his
  weight, with drag) took him to 14 m on stage 4 and knocked him out at the pop. With a lift equal
  to his weight, he rose without end. The new rule holds a slow climb: a fast throw goes flat, and
  the time of the pop is the risk.
- **F fires the rocket, not Space.** Space already spreads him in the air (the glide). One key does
  one thing.
- **A body toy takes no spot on the course.** A click on its tile puts it in the pack (a green
  ring), and a second click takes it out. Before the pull, the packed toys show on Boop.
- **In the room, a body toy goes on him at once.** The balloons lift him now. The rocket waits for
  F. `toy_pack` and `toy_fire` work with the Range off for this.
- **The flame has plain blending.** An added flame went white on the room's pale wall.
- **In the room, the balloon strings are shorter, and the bundle stays 0.4 m under the ceiling.**
  In the first pictures the bundle went out of the top of the view.
- **Sounds.** A pop is one short, dry snap. The burn is one low, soft rush. Each plays once per
  event.

Measured (stage 4, sling, pull 0.35 at 40°, tests/server/test_toybox.py):

| Build | Result |
|---|---|
| Nothing | short of the bricks (10.7 m) |
| Spring at 6.5 m | over the bricks, up to 8.9 m, lands at 17 m |
| Balloons | up to 6.8 m, against the bricks with no force (soft) |
| Rocket fired at 0.3 s | short (it drives him low) |
| Rocket fired at 0.8 s | clear |

In the room: the spring throws him up 2.2 m or more, straight up. The balloons lift him 2.5 m or
more, then pop, and he falls. The rocket's burn throws him up 1.5 m or more.

Pictures (real GPU, real mouse and keys, 1920x1080): `python tests/e2e/toybox_p3_shots.py`.

Speed (`perf_check.py --toys`, built preview, RTX 4080 SUPER): PASS. A toy put down in the room
costs no frame over 25 ms. The room throw held still in 7.3 % of its moving frames (the gate is
10 %). The Range windows are the same as before part 3.

## Part 4: the Greenhouse, a stage that needs a build

A new course, the Greenhouse (Stages drawer, after the Open Field). The pull alone cannot clear it. A
spring in the right place clears it. It opens with the clear of stage 3.

- **The stage.** A low concrete roof (3.2 m) is over the launch, from x -2 to 9.5. A glass roof (a
  barrier of 1100 N) is at 5.4 m, from x 11.5 to 19. A concrete backstop is at 23.2 m. The roof
  keeps each pull flat and low. Under the roof, he cannot climb to 5.4 m. Past the roof, he is
  already on his way down. The goal: break the glass from below, and land whole.
- **The answer.** A spring under the glass. He slides onto it, it kicks him straight up, and he
  goes through the glass at 1100 to 1700 N. The pull sets where he lands on the floor, so the
  player must match the pull to the spring's place.
- **An economy course with 2 toy spots.** It is a course row (`server/range_flight.py`), not a row
  in LEVELS. The player's own kit, the pay of a course and the carried damage apply, as on the
  Viaduct and the Field.

Decisions:

- **The spring has rubber ramps at its two ends.** The plate stood on its coils with a gap under
  it. In the first runs, a fast slide went into the gap, and the plate crushed his head (a knock-out
  at 4.3). Now he slides up a ramp onto the deck. The room spring has no ramps (a room piece has no
  ramp contact).
- **On the Range, a spring fires one time in each run.** A spring under the roof threw him up into
  the roof, he fell back on the spring, and it threw him again until the run's time end (30 s). Now
  the deck goes dark after the kick, and the run ends in about 2 s. The next launch and Again make
  it ready again. In the room a spring fires each time: the room is for play.
- **A full pull knocks him out against the roof.** This is the course's lesson about force: the
  failure shows on Boop. With the kit of a player after stage 3 (a helmet and knee pads, no chest
  pad), pulls of 0.9 and 1.0 knock him out. Pulls up to 0.8 leave him whole.
- **The mattress is not part of the answer.** The first right build was a spring and a mattress.
  The spring alone clears the same pulls, with no hurt. The mattress stays in the box: it is not a
  wrong build, only an unnecessary one.
- **The result card says the course's name.** Main's card does the same now.

The proof (`python tests/server/toybox_greenhouse_proof.py`): pulls 0.5 to 1.0 by 0.1, at 15°, 25°
and 35°, with the sling and the cannon, with three kits: "stage" (the kit after stage 3: cannon 1,
helmet 1, knee pads 1), "mid" (one more tier on each) and "top" (each item at its top tier).

| Build (stage kit, sling) | Clear | Weak | Hurt | Pulls that clear |
|---|---|---|---|---|
| Nothing | 0 | 12 | 6 | none |
| Spring under the roof (6.0 m) | 0 | 12 | 6 | none |
| Fan, pad or mattress under the glass | 0 | 12 | 6 | none |
| Spring at 11.5 m | 4 | 8 | 6 | 25°: 0.6, 0.7. 35°: 0.6, 0.8 |
| Spring at 12.5 m | 6 | 6 | 6 | 15°: 0.7, 0.8. 25°: 0.6, 0.7. 35°: 0.6, 0.8 |
| Spring at 13.5 m | 2 | 10 | 6 | 15°: 0.7. 35°: 0.6 |

The 6 hurt runs are the pulls of 0.9 and 1.0 with no build. Each run ends. No pull alone touches the
glass. A spring at 12.5 m clears at each angle, and it clears 6 of the 12 pulls that leave him
whole with no build (50 %, the floor is 40 %). A spring also clears with the cannon and with the
mid and the top kits. The near misses hit the glass at 65 to 96 % of its need.

Pictures (real GPU, real mouse and keys, 1920x1080): `python tests/e2e/toybox_greenhouse_shots.py`.
The bare pull goes under the roof and comes down short of the glass. A spring put at 12.5 m with
the mouse clears the stage, the glass falls in shards, and the deck shows spent.

Speed (`perf_check.py --toys`, built preview, RTX 4080 SUPER): PASS. A toy put down costs no frame
over 25 ms. The room throw held still in 7.8 % of its moving frames (the gate is 10 %). The Range
windows are the same as in part 3.

## The merge with main's progression

Main got the progression while this branch was open: the Shop shelves (four tiers for each item),
the carried damage of the barriers, the goal ladders and the payout's motes. Main also has a stage 2
"Skylight Drop". The merge keeps each feature of the two branches.

Decisions:

- **The course of part 4 is now the Greenhouse.** "Skylight" was the name of main's stage 2. Two
  places with one name confuse the player. The key is `greenhouse` and the glass's key is `glass`.
- **The Greenhouse is an economy course.** Main's long courses use the player's own kit, pay, and
  open after a stage (`opens_after`). A free loadout on one course only gives a different rule to
  learn. The Greenhouse opens with the clear of stage 3: the Field opens with stage 2, so each clear
  opens one new thing.
- **The Greenhouse pays at the rate 34** (first clear 170 $, a repeat 18 $). The simulated player
  (`tests/server/range_economy.py`, `side=True`) plays the Greenhouse when it opens, until it
  clears. Its rules: 1.7 to 2.9 runs for each buy, no gap over 5 runs, and 6 to 8 runs to a dream
  item. A grid of rates found one that keeps each rule for the three kinds of player: rate 32
  leaves a dream item 5 runs away, and rate 36 gives the average player a buy each 1.58 runs.
- **A weak Greenhouse run offers no kit.** The answer is a toy, not more gear. The card's offer for
  a weak run there is empty (`ANSWER["weak_greenhouse"]`).
- **The toys are a Shop class, "Toys", with the same shelves.** Each toy has an owned count, a next
  tier and a later tier, as the gear. A course toy has three steps: 1 (free), 2 (60 $), 3 (380 $).
  The balloons (90 $) and the rocket (230 $) have one step each. The prices meet the rule of the
  simulated player: an average run on the stage where the toy helps first pays 35 to 60 % of its
  price (`test_an_average_run_pays_35_to_60_percent_of_each_toy_step`).
- **A new save has a free set:** one fan, one bounce pad, one mattress and one spring. The first
  Build step needs no buy, and the Greenhouse's answer (one spring) is in the free set. The
  balloons and the rocket are the first toys to buy.
- **A toy is never "lent" and has no "None".** The Shop's free loadout of the Field lends the gear,
  not the toys. A toy is not worn, so its shelf has no "None" button. The dot on the bar's Shop
  button counts the gear buys only: with the toys, it would show at each visit. In the Shop, the
  rail marks a toy that the player can buy, as it marks the gear.
- **A tray tile with no toy says "Shop".** A click on it opens the Shop at that toy. The tray shows
  each toy, so the player sees what more there is to get.
- **A save keeps the toys.** The wallet's save has `progress.toys`. A restore merges as for the
  gear: the larger count wins, so nothing bought is lost. When the owned count goes down (a test,
  or a reset), the newest placed toys go back to the box.
- **The placed toys and the carried cracks are two separate things.** The build stays for Again
  and for each return to the stage. The barrier's damage stays with the progress, as on main. The
  picture tool checks the two after R and after Space, also while the payout's motes fly.

## One fan and one pad in the room (2026-12-08)

The room's build bar had "Bouncy pad" and "Fan" under PIECES, and "Bounce pad" and "Fan" under
TOYS. Two fans with two sets of rules break the rule of zero confusion. Now the toy box is the one
source of fans, bounce pads, mattresses and springs in the room.

- **PIECES is the plank, the peg and the spikes (keys 1 to 3).** These are not toys. TOYS has the
  fan, the bounce pad, the mattress and the spring, then the balloons and the rocket.
- **A toy that the player owns has no count in the room.** One fan bought or free gives as many
  fans in the room as the player likes. Only `MAX_PIECES` (120) limits it. The Range keeps its count
  on each stage. The orchestrator's proposal was "as many as you own". The decision goes one step
  further, for four reasons. The owner's rule is "no felt caps in the room". The builder of before
  let the player put any number of fans and pads in the room, and a count would take that away. A
  saved room with three fans must load with no loss. The room pays nothing, so a count there gives
  no progress. The Range is where a count means something: there it is the goal. A toy with none
  owned stays grey, and its tooltip sends the player to the Shop.
- **The tray tiles show no count.** A count that never goes down in the room only confuses. The
  Shop line says it: "Up to 2 on a course. In the play room, as many as you like."
- **The room's toy fan and toy pad get the size square and the strength arrow.** The builder's fan
  and pad had them (the owner's request of 2026-12-07 for size and force). A toy must not take a
  control away. The fan's arrow also aims it, up to 60 degrees from straight up: the fan of before
  aimed freely, but a toy stands on the floor, and an aim under the floor blows into it. The size of
  a pad scales the whole toy, so a big pad still stands on the floor at its low end. A toy grows no
  wider than the room: the size square stops at the walls. The spring and the mattress have no
  handles: they have one job each.
- **An old saved room loads with no loss.** A fan or a pad with no toy name (the builder of before)
  stands as it was: the same place, aim, size and strength, with its handles. The tray makes no new
  ones. The server keeps the `fan` and `pad` kinds for this, and for the test hooks.
- **Checks:** `tests/server/test_toybox.py` checks these: no count in the room, the tune and its
  limits, a save with its tune, and an old builder fan and pad that load as they were.
  `tests/e2e/test_toybox.mjs` checks one fan and one pad in the bar, the handles, and a size cap
  that is the same as the server's.
  `tests/e2e/toybox_room_shots.py` checks the bar on the real GPU: PIECES is plank, peg and spikes,
  one label has "fan" and one has "pad", no count on a tile, no two buttons overlap, and the size
  square grows the fan.
