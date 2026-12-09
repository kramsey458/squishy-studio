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

## Part 3: shop shelves (2026-12-08)

Decisions:

- **Each item is one shelf with three places: "Yours", "Next", "Later".**
  The shop showed each item as a card with a list of all its tiers. A list
  gives the player 18 prices to read. A shelf gives him one step to take and
  one step to want. "Next" has the picture, what the next run shows, and the
  price on the button (gold when the wallet holds it, else the money still to
  go and a bar). "Later" is the tier after it as a dark outline with no name.
- **An owned tier that he does not wear is a small button under "Yours".**
  The old list had a "Wear" button on each owned row. The shelf keeps the
  function ("Also yours: Hard Hat") and gear's "Take off".
- **The last tier of a row has no "Later" place.** The place before it takes
  the room: the shelf ends there, and no empty box asks a question. A row
  with its top tier on says "Top tier".
- **The mark on the Shop control was there before** (a gold dot when the
  wallet holds the price of an item). The picture tool now checks it: no dot
  with an empty wallet, a dot with $260 in the middle of the track, no dot
  when all the kit is his.
- **Four tiers on each shelf.** The Sling had four. The cannon gets a fourth:
  the Comet Coil, 37 m/s. The Glide Suit gets a fourth: the Comet Wing. Each
  body gear has nothing and three tiers.
- **No fourth tier for the body gear.** A tier must show its effect in the
  next run. The third gear tier already takes the hardest launch that the
  body can take: a full pull of the Comet Coil is 0.82 of his limit with the
  three third tiers on. A first try gave the cannon 40 m/s and the gear a
  fourth tier: at 40 m/s an arm tears with each gear, because no gear is on
  his arms. So 37 m/s is the cannon's top, and a fourth gear tier would show
  nothing. A later row for his arms would make room for both.
- **The Comet Wing has no more parasitic drag than the Stunt Glider.** A
  first try (a larger wing, S 0.56, cd0 0.030) flew less far than the Stunt
  Glider at a fast launch: more wing area gave more drag when the lift is at
  its limit. The wing is now long and thin (S 0.50, AR 8.5, cd0 0.028): the
  product S x cd0 is under the Stunt Glider's, so it is no worse at any
  speed. A test holds that rule.
- **Each tier has its own colour in the play and in its picture.** The third
  gear tier had the colour of the second one on Boop (the page cut the tier
  at 2). Now: amber, blue, steel for the gear. The Long Band is steel. The
  Comet Coil and the Comet Wing are violet, and the Comet Coil's picture has
  a gold star. A buy shows on Boop or on the launcher at the next launch.
- **The Stunt Glider costs $480 (it was $760), the Comet Coil $520, the
  Comet Wing $620, and the dream items $850, $900 and $950 (they were $1000,
  $1050 and $1100).** The reason is a larger sample of Field flights. Part 2
  had 897 m for the Super Coil with the Stunt Glider, from three flights.
  Ten flights give 464 m. So a run at the end of the track pays about $97,
  not $150, and the old prices would need 8 runs for one item. The new
  prices keep the rules: 5 runs or less for each item, 6 to 8 for a dream
  item.

Measures in the real sim (2026-12-08):

- Clean air (no fans and no pads: the first glide only), the Comet Coil with the
  third gear tiers, pulls 0.70, 0.85 and 1.00: the Stunt Glider flies 147,
  184 and 193 m. The Comet Wing flies 146, 224 and 246 m, and stays in the
  air 10, 15 and 16 s against 9, 12 and 12 s.
- The Open Field, the casual policy (spread held from 1.2 s), the same 10
  pulls from 0.60 to 1.00 for each kit. The mean distance, the median and
  the mean airtime:

  | Kit | Flights | Mean | Median | Airtime |
  | --- | --- | --- | --- | --- |
  | Super Coil, Stunt Glider | 10 | 464 m | 433 m | 47 s |
  | Super Coil, Comet Wing | 10 | 479 m | 501 m | 47 s |
  | Comet Coil, Stunt Glider | 10 | 660 m | 664 m | 74 s |
  | Comet Coil, Comet Wing | 10 | 753 m | 661 m | 76 s |

  No flight hurt him, also at a full pull of the Comet Coil. A first sample
  of 8 other pulls gave 343 m for the Super Coil with the Stunt Glider: one
  kit's mean moves by about 100 m between two samples of this size.
- The simulated player with the new rows and prices (new / average / no
  growth): first buy after run 2 / 2 / 2. The Viaduct cleared at run 24 / 19
  / 22 with 11 buys. The longest saving for one item: 5 runs (the Comet
  Wing or the Comet Coil). Dream items: 6 to 7 runs each. All 18 items
  bought at run 58 / 53 / 56.

Pictures (real GPU, 1920x1080, `tests/e2e/range_prog_shots.py --mode shop`):
a new save (`shop_new.png`), a save in the middle with $260
(`shop_mid_bar.png`, `shop_mid.png`, `shop_mid_bought.png`,
`shop_mid_flight.png`), all the kit (`shop_top.png`, `shop_top_play.png`).
The tool also checks the places of each shelf against the page's model, a
buy from the shelf, and an owned tier put on again.

Not proved:

- No person used the shelves yet.
- The Comet Wing's gain on the Field is small against the spread of the
  Field (753 m against 660 m, each from 10 flights that go from 270 m to
  1200 m, and 479 m against 464 m with the Super Coil). In clean air the
  gain is plain.
- The Field rows of the lower kits still come from three flights each. The
  larger sample moved the one row that it covers from 897 m to 464 m. The
  other rows can be as far off.
- The Comet Coil is not tried on the six stages or on the Viaduct. A player
  pulls less there. The model says that a stronger launcher always helps.

## Part 4: a ladder of goals for each skill (2026-12-08)

What a player sees. A Goals control in the bar opens a Goals page with four
ladders: Distance, Top force, Airtime and Clean landing. Each ladder has four
medals: bronze, silver, gold and platinum. A medal pays one time, with the
run that earned it. The run card shows each new medal with its pay and one
line for the nearest next medal. The Stages list ends with a strip of the top
medal of each ladder. A new medal puts a gold dot on the Goals control and
plays one short two-note cue. The play space gets no text.

Decisions:

- **The data is one table** (`server/range_goals.py` GOALS): the measure, the
  four values and the pay of each ladder, and the text of the card line. The
  page reads the table from the wallet's payload. It keeps no copy.
- **The values come from measured runs**, not from a guess. The scripted
  players of `range_proof` ran each stage, and the Field sample of part 3
  gave the flights.

  | Course | Distance | Airtime | Top force, whole |
  | --- | --- | --- | --- |
  | Stage 1 | 7.9 m | 1.3 s | 1,571 N careful, 5,268 N median |
  | Stage 2 | 13.1 m | 2.1 s | 3,251 N |
  | Stage 3 | 15.2 m | 1.6 s | 1,097 N |
  | Stage 4 | 12.4 m | 1.6 s | 8,303 N |
  | Stage 5 | 22.0 m | 1.8 s | 11,160 N |
  | Stage 6 | 32.1 m | 3.5 s | 6,215 N |
  | Viaduct | 117 m | 9.9 s | 12,836 N |
  | Field, no wings | 25 to 90 m | 3 to 9 s | 3,700 to 16,800 N |
  | Field, Paper Wings | 249 to 409 m | 23 to 36 s | (median 9,900 N) |
  | Field, top kit | to 1,213 m | to 120 s | |

  So bronze is a thing of the first runs (15 m, 1,500 N, 2 s). Silver is a
  thing of the middle stages (30 m, 5,000 N, 8 s). Gold needs wings or a hard
  stage (300 m, 10,000 N, 30 s). Platinum needs the top kit and a good flight
  (800 m, 20,000 N, 70 s).
- **Top force counts only when he stays whole.** The Range's core is "enough
  force without a knock-out or a torn limb". A record for the hit that broke
  him would pay the wrong thing.
- **Clean landing is a row of clean runs. This is different from the brief.**
  The brief said "whole and on his feet or on the mat". I built that first
  and measured it. His soft body does not stand after a flight. A measure of
  "he sits up" was true in 8 of 41 stage runs and in 0 of 18 Field flights,
  and his head was never more than 0.18 m above his hips. In the first
  picture the measure said "on his feet" and Boop lay flat on the floor: a
  medal for that reads as a lie. A mat is at three places only. A rule of "no
  warm part" also failed: the launch push sets the top load in almost each
  run, so it is a rule about the pull. The rule that a player can see: he
  ended the run whole and it got somewhere (a clear, or a Field flight of 50
  m or more). The ladder counts these in a row: 1, 3, 6, 12. A knock-out or a
  torn limb starts the row again. A whole run that did not clear changes
  nothing, so a learning player loses no row for a short throw. The ladder
  pulls against Top force, which is the tension of the Range.
- **The pay is $3, $8, $20 and $100.** A medal is news, not income. The first
  values ($4, $10, $30, $100) broke the rules of the simulated player: the
  average player bought after each 1.55 runs and one dream item came after 5
  runs. A grid over the pay showed that the rules are close to their limits:
  a few dollars move a buy by one run. So the medals pay a little less, and
  eight items of the track cost about 4 % more (Heavy Coil $115, Puffy Vest
  $125, Giant Band $175, Crash Helmet $250, Spring Guards $290, Stunt Armor
  $345, Paper Wings $355, Super Coil $375). The pace of part 2 stays.
- **A medal is not part of "a run's pay".** The card's count of runs to the
  next buy uses the run's own pay. A medal comes one time and would make the
  count too good.
- **The card names one next medal:** the ladder with the largest share of its
  step done. A ladder with no value yet is not named, so the first card does
  not tell a new player about a ladder that he did not touch.
- **The cue** is two short triangle notes (0.07 s and 0.11 s), softer than
  the clear's notes, one time for a run with a new medal, after the clear's
  notes.
- **The play room pays nothing and gives no medal.** Only runs of the Range
  reach the ladders.
- The save keeps the best values, the row now and the medals paid. A save
  with a best value and no medal (an older save, or a changed one) gets the
  medal's pay one time at the next run that reaches the value, not at load.

The simulated player with the medals and the new prices (new / average / no
growth):

- First buy after run 2 / 2 / 2. The Viaduct cleared at run 23 / 19 / 23 with
  11 buys. Runs for each buy on the track: 2.09 / 1.73 / 2.09. The longest
  saving for one item: 4 / 4 / 3 runs. Dream items: 6 to 7 runs each. All 18
  items at run 55 / 51 / 54.
- First medal at run 3 / 2 / 3. Medals on the track: 9 / 9 / 10. 14 of 16
  medals at the last buy. The longest row of track runs with no medal: 6 / 5
  / 6. Medal pay on the track: $64 / $64 / $84, and $324 in all.
- The real sim agrees for the start: the steady scripted player got medals at
  runs 1, 2, 4, 4, 10, 11 and 14 of its 17 runs with the first values.
- The rules are tests (`tests/server/test_range_economy.py`): a first medal
  by run 3, eight or more medals on the track, no row of more than 8 track
  runs without one, medal pay on the track less than a tenth of the track's
  prices, and medals left to earn at the last buy.

Pictures (real GPU, 1920x1080, `tests/e2e/range_prog_shots.py --mode goals`):
a new save's Goals page (`goals_new.png`), the card of a first run with its
medals and the next-medal line (`goals_card.png`, `goals_card_bar.png`), the
bar after the player read the page (`goals_after.png`), a save in the middle with 9
of 16 medals (`goals_mid.png`) and its Stages list with the strip
(`goals_stages.png`). The tool also checks that the card's medals are the
medal lines of the pay, and that the dot goes when the page closes.

Not proved:

- No person played with the goals yet.
- The owner asked for "on his feet or on the mat". The ladder does not do
  that, for the reasons above. If Boop gets a way to land on his feet (a
  reflex, or a piece of kit), the measure can come back as data.
- The simulated player has no hurt Field flight, so its platinum landing
  medal (run 27) is the soonest possible. A real player breaks rows.
- The platinum force medal (20,000 N, whole) and the platinum distance medal
  (800 m) are far goals. The sample had whole hits to 16,800 N on the Field
  and one of 35,522 N on stage 5, and flights to 1,213 m. The simulated
  player's mean flights do not reach them.
- The cue was not heard by a person in the mix of a real session.

## Part 5: the payout as motion (2026-12-08)

What a player sees. When a run ends, gold motes fly to the money pill from
the places that earned the pay. The prize of a stage leaves the goal. The
distance pay leaves the place where he landed. The airtime pay leaves the top
of the flight. A larger share sends more motes and larger motes. The pill
counts as the motes land. A click or a key ends the motion at once, and R and
Space start the next try in the same press.

Decisions:

- **A plan, then a picture of the plan.** `payoutPlan` in
  `client/src/range_payout.js` makes one group for each place from the pay
  lines of the run: its cents, its share, its motes and their size. It is
  plain logic with tests. The screen part only draws the plan. The old motes
  (all from Boop, one size) are gone from `range_money.js`.
- **The places are data** (`PLACE_OF_KIND`, `PLACE_OF_MEDAL`). A stage's
  prize leaves the goal: the last goal that he met, or for a weak try the
  goal that he hit hardest. A medal leaves the place of its ladder: distance
  and landing from the landing place, airtime from the top, top force from
  his last hit on a goal. A place that a run does not have uses the nearest
  one, and at the end the landing place.
- **Both more motes and larger motes for the larger share.** The brief said
  "larger for the larger share". A count alone reads weakly when a place has
  one mote, and a size alone hides the amount. The size goes from 12 px to
  30 px with the square root of the share, so a share of 5 % is still seen.
- **The count follows the pay against the usual pay** (a slow mean of the
  runs' own pay, with no first-clear prize and no medal): 4 motes under half
  of the usual pay, 6 for a usual pay, two more for each doubling, 16 at
  most. A first clear sends 10 or more: it is the large moment of a stage.
  The first numbers (3 to 14 motes, 9 px to 22 px) looked thin in the first
  picture at 1920x1080, so they went up.
- **The top of a long flight is off the page.** Its motes come from the edge
  of the page in its direction (on the Field: the top left, the sky behind
  him). In the first picture one of these motes flew over the bar and off the
  page. Now a way that starts near the top bends down, and the picture tool
  checks each mote's place during the motion.
- **A soft ring at a place on the page** when its first mote leaves. It ties
  the motes to the thing that earned them, with no text.
- **The pill counts in steps.** Each mote carries a part of the cents, and
  the parts add to the pay exactly. The pill makes a small pulse for a mote
  and a large pulse at the end of a first clear.
- **The skip takes nothing from the press.** One listener in the capture
  phase ends the motion on a key or a click. It does not stop the event, so
  R, Space and each button do their job in the same press. A held key does
  not count: a player who holds Space in the air to the end keeps the motion.
  A skip shows the wallet's money with no count. A buy while the motes fly
  also ends the motion, so the pill never shows more than the wallet.
- **It is short.** The last mote leaves 0.76 s or less after the first, and a
  mote flies 0.52 s to 0.9 s. The whole motion ends inside 1.7 s.
- **This part adds no sound.** The brief allows one cue for a medal only.
- "Less motion" in the system: no mote flies, and the pill shows the money at
  once.

Measures (real GPU, 1920x1080, `tests/e2e/range_prog_shots.py --mode payout`):

- A first clear of stage 1 ($50 prize, two bronze medals of $3): 10 motes.
  The goal sends 8 motes of 29 px. The place of the hit and the landing place
  send one mote of 16 px each. The pill ends on $56.
- A Field flight with Paper Wings (100 m, $69 with its medals): the landing
  place sends 4 motes of 26 px, the top of the flight sends 1 mote of 21 px
  from the top left edge, and the top force medals send 1 mote of 19 px.
- R in the middle of the motion: the room came back in 40 ms. The same press
  with no payout in the air: 40 ms.
- A key and a click each ended the motion in the same frame: no mote on the
  page, and the pill on the wallet's money.

Pictures: `payout_stage.png` (a first clear, in the middle of the motion) and
`payout_field.png` (a Field flight). The tool also checks: the groups add to
the run's pay, each mote starts on the page, no mote leaves the page or goes
over the bar away from the pill, and no text is over the play space.

Not proved:

- No person saw the motion in play. A still picture shows the places and the
  sizes. It does not show the feel of the timing.
- The picture is at 0.28 s, so it shows the first motes only.
- The camera settles on Boop after a long flight. The motes start at the
  page point of each place at the end of the run and do not follow the
  camera. On the Field the start can drift from Boop by the end of the
  motion.
- The top force medal leaves his last hit on a goal. On the Field there is no
  goal, so it leaves the landing place.
- A card with many medals (a save with no goals record that flies far) is
  tall: 7 to 10 medal lines. A real player gets one to three in one run.

## Part 6: the hurt zone, and a buy that never feels like a loss (2026-12-08, branch `prog2`)

A play-through in real Chrome with a new save found two faults:

- A full pull knocked Boop out in the launcher, with each launcher. Nothing
  showed the limit before the release.
- The card offered the Super Coil ($375). After the buy, the pull that worked
  before (0.8) knocked him out at the launch.

What a player sees now: the launcher's gauge has an amber collar where the
launch starts to strain him and a red part with a hatch where the launch
itself hurts him, with the gear that he wears. The fill becomes red in that
part. Boop's face shows fear from the amber part and full fear in the red
part, and the launcher's bands or coil show the strain in the same places.
Body gear makes the red part smaller. A stronger launcher makes it larger. A
green mark on the gauge shows his last good shot at the same speed, also
after a launcher buy. The card and the "Next" shelf offer the body gear
before a launcher that his body cannot use yet.

Decisions:

- **The zone comes from the real solver, not from a copy of its numbers.**
  `tests/server/measure_launch_load.py` launches Boop with each launcher tier
  and writes the top load of each body part to
  `server/range_launch_load.json` (4 materials, 8 launcher tiers, 3 angles,
  29 pulls). `server/range_launch.py` compares these loads with the limits
  that the sim uses for the kit (`limits_of`, the same function). The server
  sends the zone in `kit.launch_zone`. Reason: the launch load does not
  change with gear, so one measurement serves each kit, and a limit that
  changes in the sim moves the zone with no second edit.
- **The measurement runs in free air to 0.25 s after the release.** Reason:
  the limbs whip after the push. A full pull of the Giant Band broke both
  arms 0.083 s after the release with the top gear on, outside the sim's
  launch window. A table of the launch window only said "whole" where the
  player saw a pop. The loads settle about 0.2 s after the release.
- **Three angles for each launcher, and a straight line between them.**
  Reason: the load changes with the aim (the Heavy Coil with the Puffy Vest
  hurts from pull 0.93 at -6 degrees), and the gauge must agree with the aim
  that the player holds.
- **The edge has a reserve of 3 % (`MARGIN = 0.97`).** Reason: two launches
  with the same pull differ by up to 1.5 % in load, because the seat is a
  soft contact. A band that says "safe" must be safe. The cost: a pull a
  little in the red part can leave him whole.
- **The amber part starts at 75 % of the limit (`RISK_SHARE`).** This is one
  of the sim's own load steps, and a test holds it there.
- **Point 3: the first full pull of the free Sling still hurts him.** The
  owner's rule in `docs/RANGE.md` section 5 is "A full pull is always too
  hard", and the limit is the skill of the game. The gauge teaches it before
  the release: the red part of the free Sling starts at pull 0.83, stage 1
  clears from pull 0.60, and his face shows fear from 0.74. A new player who
  pulls full sees the red part first. The other choice (a safe free Sling)
  moves the first lesson to the first buy, and then the first buy is the
  thing that hurts him. That is the fault of point 2 again.
- **Each stage has a wide clear window under its red part** (measured with
  the stage's own kit): stage 1 clears from 0.60 and hurts from 0.83, stage 2
  0.60 and 0.82, stage 3 0.65 and 0.79, stage 4 0.65 and 0.93, stage 5 0.65
  and 0.93, stage 6 0.75 and 0.96.
- **The root cause of the Super Coil fault.** With the Puffy Vest the body
  limit is the same for each launcher: 24.1 m/s. The Heavy Coil gets there at
  pull 0.93, the Super Coil at pull 0.71. So the Super Coil gave no faster
  whole launch, and a pull of 0.8 was in its red part.
- **The body before the power (the offers).** Rule a: a gear holds a launcher
  tier when the fastest whole launch does not grow by 5 % with the tier
  (`USE_GAIN`) and his last pull is in the tier's red part. Rule b: a
  launcher comes after each gear tier of the stage's kit that he does not
  own. The gear takes the launcher's place in the offers, and the launcher
  comes right after it. The shop shelf and the card say why in one line
  ("Buy the Stunt Armor first: his body cannot take a faster launch yet").
  The player can still buy the launcher. Reason: an offer is a promise that
  the next try is better. I tried rule a with no last pull: it cost the
  no-growth player two buys on stage 3. With the last pull, a player who
  pulls low gets the launcher at once.
- **The mark keeps the speed, not the pull share.** After a buy of the Super
  Coil, a clear at pull 0.80 of the Heavy Coil (20.8 m/s) stands at 0.61 on
  the new scale. Reason: the proposal asked that the old speed stays at a
  pull that he finds at once.
- **Two prices changed, as data.** Comet Coil $520 to $495 and Dome Helmet
  $850 to $880. Reason: with the new offer order two journeys with a side
  stage broke a pace rule by one run. A scan of prices found these two
  values: each pace rule passes in the six journeys of the test.
- **The two card lines.** "Under: Boop flew under the glass.", "Over: Boop
  flew over the glass." (the sim records the height of his centre where he
  passes the goal's far edge, `last_run.passed`), and "Too soft: the bricks
  took 78% of the force they need."
- **No new sound, no text and no number over the play space.**

The zone (default material, at the stage's aim):

| Kit | Amber from | Red from | Limit | Fastest whole launch |
|---|---|---|---|---|
| Free Sling, no gear, 20 degrees | 0.74 | 0.83 | torso | 15.0 m/s |
| Thick Band, Hard Hat | 0.58 | 0.74 | torso | |
| Heavy Coil, Puffy Vest, -6 degrees | 0.64 | 0.93 | torso | 24.1 m/s |
| Super Coil, Puffy Vest | 0.49 | 0.71 | torso | 24.1 m/s |
| Super Coil, Stunt Armor, Foam Pads | | 0.76 | a leg | 25.9 m/s |
| Super Coil, Stunt Armor, Spring Guards | | 0.96 | | 32.5 m/s |
| Comet Coil, top gear, 10 degrees | | none | | 37 m/s |

The simulated player (rule 5 is new: no buy makes the next try worse on the
stage that he plays, `worse_buys` is empty):

| Player | First buy | Track runs | Runs per buy | Longest gap | Dream gaps | All kit | Knock-outs | Worse buys |
|---|---|---|---|---|---|---|---|---|
| new | run 2 | 24 | 2.18 | 4 | 6, 7, 7 | run 55 | 0 | 0 of 10 |
| average | run 2 | 19 | 1.73 | 5 | 6, 6, 7 | run 52 | 1 | 0 of 9 |
| no growth | run 2 | 23 | 2.09 | 3 | 6, 7, 7 | run 54 | 0 | 0 of 10 |

Buy order of the new and the average player: Hard Hat, Foam Pads, Thick
Band, Puffy Vest, Heavy Coil, Crash Helmet, Spring Guards, Stunt Armor, Paper
Wings, Super Coil, Stunt Glider, Comet Coil, Comet Wing, Dome Helmet, Piston
Guards, Shell Armor, Giant Band, Long Band. The Stunt Armor now comes before
the Super Coil. A second test gives the model the old offer order and no
gauge: the rule finds the fault of the play-through there.

Tests: `tests/server/test_range_launch.py` checks ten edges against the real
sim (a pull 0.04 under the edge leaves him whole, a pull 0.12 in the red part
hurts him), that gear shrinks the zone and a stronger launcher grows it, the
offer order, and "over" and "under". It also flies each of the six stages
with a pull under the red part of the stage's own kit: each one clears. The
clear launch of stage 3 in the level data (pull 0.80) is at the edge of its
red part (0.79), so the test flies stage 3 at 0.75.

Pictures (real GPU, 1920x1080, `tests/e2e/range_prog_shots.py --mode gauge`):
four kits, each with a small, a mid and a full pull, and
`gauge_super_mark.png` with the mark of the last good shot on the Super
Coil's scale. The tool checks that the page's zone is the server's zone at
the aim, that the small pull is safe and the full pull is in the red part,
and that the fear grows with the danger.

Not proved:

- No person played with the new gauge. The pictures show that the band is
  there. They do not show that a new player reads it before the first
  release.
- The model puts its full force at the scripted clear pull. That pull is 0.10
  to 0.15 above the least pull that clears, so the model is conservative.
- The zone is for free air. A low launcher that aims down throws him at the
  ground, and that hit is not in the zone.
- The last pull is not in the save. After a reload the offer rule takes a
  pull at the edge of the red part until the next launch.
- No test has a real flight under the glass. The "under" line has a test
  with set heights, and one real flight proves "over".
- The hatch of the red part is small at 1080 lines. The colour carries it.
