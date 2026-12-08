# Work log: the Range's progression (branch `prog`)

The owner approved this job on 2026-12-08 with the words "go progression".
His prime goal: "an addicting, exciting, progress-filled core loop". The base
is two private studies of the structure of classic launch games. Only ideas
of structure carry over. No name, text, art, level or price table of another
game is in this work.

Each decision below has its reason. A number with the mark (dv) is a design
value.

## Part 1: barriers keep their damage

What a player sees: a try that did not break the barrier leaves a crack on
it. The crack is still there after "Again". Each more failed try adds a crack
and all the cracks grow. The barrier's bar starts with a dark red part. The
same launch that failed three times breaks the barrier on the next try. After
a clear the barrier is whole on the next visit.

Decisions:

- **The kept damage is a share of the whole need** (`carry`), and the barrier
  needs `need x (1 - carry)` on the next try. Reason: one number is the
  physics, the bar and the save.
- **A try keeps 0.35 times its share of the whole need (dv).** Reason: a near
  miss at 90 % breaks on the next equal try, a middle hit at 50 % on the
  fourth. Each failed run is a step forward, and a better hit is a larger
  step.
- **A hit under 45 % of the need keeps nothing.** This is the crack threshold
  that the sim had already. Reason: the owner's limit, "repetition alone
  never breaks a barrier that the player's gear cannot nearly break". A
  player who cannot crack the whole barrier gets no gain from repetition.
- **The cap is 70 % of the need** (the owner's number).
- **What cracks, stays.** The threshold is 45 % of the need of that run, not
  of the whole need. Reason: a crack that showed in the run and was gone
  after "Again" would be a lie of the read-out.
- **A barrier that broke in a failed run stands again** with one full step of
  damage. Reason: stage 6 asks for three breaks in one launch. A barrier that
  stayed broken would make that stage three small stages.
- **A target keeps no damage.** A bell does not crack. Stage 3 stays a stage
  of aim and of the launcher choice.
- **The cracks spread along the barrier.** The same launch hits the same
  place. Cracks at the same place would hide each other. The page draws the
  crack of each kept try beside the last one (`range_slabs.js` CARRY.spread).
- **The bar shows this run's hit only, over the kept damage.** Before, the
  bar showed the best hit of all tries. Now the kept damage is that memory.
  A hit that left no crack leaves no memory, which is true.
- **The stage proofs measure whole barriers.** The test hook
  `range_kit {"carry": false}` makes each try start whole. `StageRig` and
  the flight proof use it by default. The game's default is on.

Checked: `tests/server/test_range_carry.py` (6 tests), one more test in
`tests/e2e/test_range_hit.mjs`, and real-GPU pictures at 1920x1080 by
`tests/e2e/range_prog_shots.py --mode carry`. On the page, an equal weak
launch at stage 1 (47 % of the need) failed four times and broke the door on
try 5. At stage 4 (66 % of the need) it broke the bricks on try 3.

Not proved: no person has played it. The look of six cracks on a narrow
barrier is heavy (black bands). It reads at once, but it is not pretty.

## Part 2: prices and pay that a simulated player proves (2026-12-08)

Decisions:

- **The long courses are in the economy.** Before, the Brick Viaduct and the
  Open Field gave a free loadout and paid nothing. Now they use the player's
  own kit and they pay. Reason: the brief asks for the Field in the economy,
  for "a longer glide" on a shelf, and for coins from the landing place and
  the top of the flight. A course with a free top kit also made each buy
  feel small.
- **The Viaduct is stage 7.** It opens with the clear of stage 6 and has a
  wall prize ($140 rate, $600 first clear, $70 repeat). The six stages stay
  the count of "stages open".
- **The Field opens with the clear of stage 2.** The free Spring Cannon comes
  then, and the Field needs a launcher that flies. Its row comes to the
  Stages list with that clear, and the card of that clear names it ("New in
  Stages: the Open Field."). A locked row would be one more control to read.
  The look keeps the Field out of the top bar (a decision from before: the
  bar does not name a course twice).
- **The Field pays for distance and airtime in bands.** The first metres pay
  most. Reason: the Field's distance changes much from flight to flight (the
  measure below). Flat pay for each metre would let one lucky chain buy half
  the shop.
- **The Field is the answer to "no dead end".** It has no goal, so it always
  pays. A player who is stuck on a stage can earn there with no skill.
- **Wings act on the long courses only.** The Glide Suit is a kit row with a
  price. On the six short stages it does nothing. Reason: the windows of
  those stages were measured with no wings, and the brief forbids a change
  of physics.
- **New tiers.** Sling tier 3 (the Long Band, 32.6 m/s: the speed that the
  courses had as a free item). Gear tier 3 for the helmet, the kneepads and
  the chest pad: the three dream items. The cannon stays at 4 tiers and the
  wings at 3: a fourth step there needs physics that this job may not touch.
- **The card offers what the stage needs.** After the answer to a failure
  the card ranks the kit that the stage was built for (`tests["kit"]`)
  before the rest. Before, it ranked by price only. Reason: "the next
  useful item" must be a thing that the next run shows.
- **Prices.** The Heavy Coil ($110) is now cheaper than the Puffy Vest
  ($120). Reason: the player with no skill growth needs the coil to ring the
  bell of stage 3. With the old order he bought the vest first and then
  saved 6 runs for the coil.
- **The rule "an average run pays 35 % to 60 % of the next useful item" is
  tested as runs for each buy.** On the track a player buys an item each 1.7
  to 2.9 runs. Reason: the first-clear prize is 5 times the rate, so the
  share of one run goes from 0.2 to more than 1. The mean of those shares
  says little. The count of runs between buys is what the player feels.
- **The side log's word now has its number.** The wallet did not send the
  share of a pay line, so the log said "force" and never "64% force". The
  wallet sends `value` now. Found while the Field's lines got their words.

The simulated player (`tests/server/range_economy.py`) is a model. It plays
the real wallet, the real prices, the real card offers and the real rule of
kept damage. The flight is a model: a try gives a share of the clear force
(aim plus learning, times launcher power), gear under the stage's kit means
a knock-out at a hard hit, and the Field's distance for each kit is the mean
of three flights of the real sim (`tests/server/measure_field_kits.py`).

| Player | First buy | Runs to the Viaduct's clear | Buys on the track | Runs for each buy | Longest saving | Dream items |
|---|---|---|---|---|---|---|
| new (aim 0.55, learns) | run 2 | 24 | 10 | 2.4 | 4 runs | 7, 7, 7 runs |
| average (aim 0.70, learns) | run 2 | 19 | 10 | 1.9 | 4 runs | 7, 7, 7 runs |
| no skill growth (aim 0.70) | run 2 | 22 | 10 | 2.2 | 3 runs | 7, 7, 7 runs |

The scripted new player on the real sim (`tests/server/range_proof.py --part
player`, the six stages): 17 runs, 8 buys (2.1 runs for each buy), the first
buy after run 1, no gap over 5 runs, 7.65 minutes at the design's 27 s a run.

What the real sim found, that the model could not:

- **A stronger band broke stage 2 for the scripted player.** With the first
  prices the Thick Band ($45) was the second buy. He bought it on stage 2.
  Then a pull of 0.70 flew over the skylight and a pull of 0.80 knocked him
  out at the launch: 119 failed runs. The model says "more power helps". On
  a lob stage that is false. Decision: a stage can name rows that the card
  does not offer while it is the stage to play (`offer_skip`, level data).
  Stage 2 names the Sling. The Shop still sells it, and a player who buys it
  there can wear the old band again.
- **The stuck-player check has the new rule.** Before: all the buys that a
  stage's kit asks for are at most 3 failed runs away. Now: each buy is at
  most 5 failed runs away, cheapest first (the brief's number). The Super
  Coil went from $420 to $360 for it: at stage 6 it was 6 runs away. With
  kept damage the scripted player cleared stage 6 in 3 runs with neither
  the Super Coil nor Stunt Armor.

Measured on the real sim, 2026-12-08:

- The Field's distance is chaotic. With the Spring Cannon and Paper Wings,
  three flights gave 28 m, 175 m and 1175 m. The mean distance grows with the
  kit only in large steps: no wings 70 to 250 m, wings 200 to 500 m, the top
  cannon with the top wings 900 m.
- A full pull of the cannon on the Field knocks Boop out at the launch with
  each kit up to Stunt Armor. With the three dream items he takes it (launch
  crush 0.76 of his limit). That is what a dream item shows in the next run.
- The Viaduct needs the Heavy Coil and Paper Wings to reach its wall. With no
  wings Boop hits the middle pier at 78 m.

Not proved:

- The model's flight is not the sim. The numbers of runs for each stage are
  a model's. The real-sim scripted player (`tests/server/range_proof.py`)
  still covers the six stages.
- The second wings tier shows no clear gain on the Field with the first two
  cannons (mean 199 m against 459 m, and 497 m against 462 m). The measure
  has three flights for each kit. A fair answer needs more flights, or a
  Field that is less chaotic. That is flight physics: not this job.
- The model says that a stronger launcher always helps. The real sim showed
  one stage where it does not (stage 2). Other such cases can exist for a
  kit over the stage's own. The model cannot find them.
- On the page, a Field flight with the first cannon, a Hard Hat and no pads
  ended with a lost limb at 88 m (half pay, $14). The Field is hard on a
  body with no gear. That fits "gear for durability", but nobody has judged
  the feel.
- No person has played the new prices.
