# The Range: design of record

Status: 2026-12-07. The outcome of two rounds of design discussion between
the orchestrator and big dawg, on the owner's request. The owner's words on
the identity of the Range are in `docs/MVP.md`, section "The Range: its core
identity". They are fixed. This page says how the first slice is built.

Target: a desktop browser, 1280x720 and 1920x1080, mouse and keyboard.
A number with the mark (dv) is a design value until a script measures it.

## 1. The idea in one paragraph

The Range is a soft-body stunt lab. The right wall of the play room opens on
a Stunt Track: a row of rigs made by hand. In each rig the player launches
Boop to break a barrier or to hit a target, and Boop must stay whole. Too
weak, and the goal is not met. Too hard, and Boop is knocked out or loses a
limb. Every launch pays. Money buys gear that Boop wears and stronger
launchers. Only ideas of the classic launch game carry over: short runs, no
dead run, a buy every few runs, each buy visible on the next run.

## 2. Why there is a window to calibrate

A barrier that needs 3 kN pushes back with 3 kN. If one number judged the
barrier and Boop, there would be no window, only a gear check. The Range
uses what a soft body has and a rigid ball has not:

- **The barrier breaks on the push of the whole body** (the impulse of all
  of Boop into its face, shown in newtons).
- **Boop is hurt locally:** by the crush of one part, or by a limb that
  stretches too far.
- So the same hit breaks the barrier and keeps Boop whole when it lands
  square on an armoured part, and it knocks him out when it lands crooked on
  a bare one.
- **"Too hard" has three real causes**, each a real contact in the
  simulation and none a hidden multiplier: the launcher itself, the hit
  before the barrier gives way, and the hard surface behind the barrier.

## 3. The loop and the structure

- Six stages in sequence. A cleared rig goes, and "Next" brings the next
  one. A small drawer goes back to a cleared stage. After a page load with
  a save, the Range opens at the newest open stage, not at stage 1
  (2026-12-08, the playtest: a reload put the player back on stage 1).
- No stars, no timers, no ads, no second currency. The one score is the
  count of launches for the whole track.
- After a knock-out or a limb pop, Boop tumbles for 1.2 s (dv). Then the run
  card shows: one line with the result or what happened, as a fact
  ("Knocked out on the bricks.", "Short: Boop did not reach the door."; no
  advice since 2026-12-09), the pay, the Shop offer
  (the buy that answers the failure first, then the cheapest: its name, its
  price, and "You can buy it" or the money still to go), and "Again" or
  "Next". The next launch is ready in 2 s or less. The card has no buy
  buttons: the player buys in the shop (section 7, "The shop").
- **The read-out (2026-12-09).** Under the card's line, an info panel shows
  what happened, as facts. It gives no advice: the player picks his own way
  (the owner: "just have it be a info panel the player can determine how to
  proceed with the info"). After a hurt run: a figure of Boop with each part
  in the colour of its load (fine, bruised from 50 % of its limit, near its
  limit from 75 %, hurt), the gear that he wore, and a row for each part
  that gave out or came near its limit (at most three). A row shows the
  part and its state, a picture of what it hit (turned as he met it) with
  his speed into it, the load against the part's limit, and the part's
  cover. A strip of the course shows his path and a numbered mark at each
  hurt. After a miss: the strip shows the gap to the goal ("1.0 m short"),
  or "over it", "under it", "hit above it", or the share of the force.
  After a clean clear: nothing, or only the figure when a part came near
  its limit. Each number is a number of the run's record
  (`last_run.hurt`, `server/range_readout.py`). Nothing of it goes over the
  play space, and it plays no sound. `docs/worklog/hurt-readout.md` has the
  design.
- **The speed and hit meters (2026-12-09).** Two bars (320 x 20 px) in a
  row of their own in the top band (never over the play space), on one
  scale of speed. A speedometer and a burst mark the two bars. The speed bar shows
  the pull's launch speed while he aims, his speed in flight, and the top
  speed after the run. The hit bar jumps to each hit's force and holds it.
  A green mark is what breaks the next goal (the goal's need), with the
  goal's picture over it (bricks, glass, the door...). A red mark is where a
  hit on a hard surface starts to hurt him with his gear (on the hit bar:
  what the struck part could take), with a knocked-out Boop over it.
  **The marks follow the pose that is held now (2026-12-09, ship-3-ui),** in
  the pull and in flight: each pose that he owns has its own marks
  (SCENE.range.meters.marks.poses). The red mark comes from the pose's own
  table (the loads of his parts with its key down). The green mark comes
  from the table with no pose and the pose's gain on a goal: a braced hit
  counts 2 times. On the Gong with S held the green mark is at 13.1 m/s and
  the red mark at 16.9 m/s (no pose: red 23.5, green 26.5): the real runs
  ring the gong whole at 14.3 m/s and knock him out at 17.6 m/s
  (`tests/server/test_range_poses.py`). After the run the card shows the
  marks of the pose of the hit that decided it.
  **The colours (2026-12-09, ship-3-ui):** red means "a hit hurt him". The
  speed bar's fill is never red: it is plain, and green past the green mark.
  The hit bar's fill is red only when that hit hurt him, and green only for a
  hit on the goal that met its need. On a run that ended whole the card has
  no red bar. The run card has the same two bars. The marks come from a table
  measured in the real sim (`server/range_impact_load.json`, one table for no
  pose and one for each pose) and the game's own rules
  (`server/range_meters.py`); `docs/worklog/hurt-readout.md` has the design.
- The same launch on the same barrier gives the same result: `range_again`
  resets the air tick, the barrier accumulators and puts Boop in one exact
  rest pose.
- **Barriers keep their damage (2026-12-08).** A failed try leaves its crack
  on the barrier for the next tries of that stage, and the cracks grow with
  the measured force. The kept damage lowers the force that the barrier
  needs. The rules (`server/range_hit.py`, design values):
  - a hit under 45 % of the need leaves no crack and keeps nothing, so
    repetition alone never breaks a barrier that the player's gear cannot
    nearly break;
  - a hit that cracks the barrier keeps 0.35 times its share of the whole
    need: a hit at 90 % breaks the barrier on the next equal try, a hit at
    50 % on the fourth;
  - kept damage counts for 70 % of the whole need at most;
  - a clear makes the stage whole: a new visit starts with no damage;
  - a barrier that broke in a run that failed (a knock-out after the
    break) stands again with the full step of damage;
  - the save keeps it with the player's progress.
  The cracks are the read-out: one crack for each kept try (six at most),
  and all of them grow while the barrier gets weaker. The barrier's bar
  shows the kept damage as its first part (dark red, hatched), and the hit
  of this run fills on from there. A target (the bell) keeps no damage.

## 4. The six stages

| # | Rig | Size (dv) | Layout | Goal | It teaches |
|---|---|---|---|---|---|
| 1 | Cardboard Door | 12 x 5.5 m | Sling. A cardboard door (1.2 kN) 2.3 m high at 8 m, under a concrete lintel (0.3 m thick, from 2.46 m up). A foam backstop at 12.6 m | Break the door, stay whole | Calibrate the pull (a full pull knocks him out at launch), and aim through the doorway |
| 2 | Skylight Drop | 18 x 8.5 m | Sling. A concrete divider 3 m high at 6 m. A glass roof (0.84 kN) 2.5 m high from 8 to 16 m. A concrete end wall | Lob over the divider, dive through the glass, survive the floor | The high lob. Spread to line up, tuck to dive, spread to land. It gives the Spring Cannon for free |
| 3 | Bullseye Bell | 18 x 5.5 m | Sling or cannon. A low steel beam at 9 m. A bell (0.42 kN) at 15.5 m. A concrete backstop | Pass under the beam, ring the bell, survive the stop | The choice of launcher, and the upper limit |
| 4 | Brick Wall | 20 x 6 m | A brick barrier (3.0 kN) at 12 m. A concrete backstop at 19 m | Break the bricks, brake before the backstop | Gear, and the spread as a brake after the break |
| 5 | Skip and Dunk | 26 x 6.5 m | A ledge 3 m high. A low ceiling. A bounce pad on the floor at 12 m. A wood shutter (1.8 kN) on a shelf at 24 m | Stay low, skip off the pad, break the shutter, land whole | Materials: Rubber skips, Dough stops dead. It shows the material switch |
| 6 | The Big Wall | 36 x 9 m | A tower 4 m high. Glass (0.6 kN), a bounce pad, timber (1.35 kN), a big brick wall (1.85 kN), a foam mountain | Break all three in one launch, land whole | Everything together |

The rigs are data. They are built from the same pieces as the room builder
(plank, peg, spike board, bounce pad, fan), plus three Range pieces: a
barrier, a target and foam.

**The stage width is a free value, 60 to 300 m tested** (2026-12-07). The
Range's piece space is up to 320 m wide (the room builder keeps its 40 m),
and its broad phase holds only the cells with a piece, so a tick costs the
same on a wide stage. Stage 1's door moved 280 m down a 300 m stage gives the
same clear (the hit force within 8 percent: float32 positions far from the
origin and the chaotic soft contact). The view, the backdrop and the
overview have no fixed width (section 8).

## 5. Launchers and gear

Two launchers with two identities (the launcher decision, 2026-12-07):

- **Sling, the high lobber** (owned at the start): 18, 22, 26 m/s at a full
  pull, over a fixed stroke of 0.45, 0.60, 0.65 m. Aimed from 0 to 85 deg.
  Its pouch holds Boop upright by his chest (the torso only), and the band
  lets go like a spring, so the load on his chest grows with the square of
  the pull. An over-pull knocks him out through his chest.
- **Spring Cannon, the flat breacher** (free after stage 2): 18, 26, 34, and
  37 m/s for the Comet Coil (2026-12-08), over a stroke of 0.30 m, head first along the barrel. Aimed from -30 to
  45 deg. Its piston pushes his trunk (the chest and the hips). An
  overcharge crushes his hips or his legs.
- Neither one is the better one: only the sling lobs above 45 deg (over
  stage 2's divider), and only the cannon aims down and gives 26 to 34 m/s
  head first (stages 4 to 6).
- Both push Boop with a real moving surface. The launch load comes from the
  simulation.
- **Gear, worn on Boop's body, three tiers each (`server/range_progress.py`
  KIT holds the numbers):**
  - Helmet: the head takes 1.6 times, then 2.4 times, then 3.2 times the
    load. It adds mass, so a tuck hits harder.
  - Kneepads: the legs take 1.45 times, then 2.2 times, then 2.8 times.
  - Chest pad: the torso and the pelvis take 1.43 times, then 2.4 times,
    then 3.2 times.
  - There is no fourth gear tier (2026-12-08). The third tier takes the
    hardest launch that his body can take: above 39 m/s an arm tears, and
    no gear is on his arms. A fourth tier would show nothing in the next run.
- **A full pull is always too hard (2026-12-07; replaced by the hurt window
  of 2026-12-08, the next point).** The gear that a player
  owns on a stage holds the launch that the stage needs, not a full pull:
  the launcher's own push knocks Boop out or pops a leg at a full pull of
  either launcher, at every angle (the sling through his chest, the cannon
  through his hips or legs). So the player calibrates the pull on every
  stage, and better gear moves the limit up, never away. The max-gear player
  at the end of the track may clear old stages with ease (the power growth).
- **The hurt window (2026-12-08).** The owner: "if i fail because boop breaks
  something i should see and feel it". The rule above put each too-hard pull
  in the launcher: on 15 of 16 stage and kit rows no pull over the clear
  band hurt him after the launch. Now the launch is gentle on the body and the stop
  at a wall is not. In the launch's window (the plate's push, then 0.25 s or
  his first touch) each limit is 1.25 times higher (`range_levels.LAUNCH_HOLD`,
  and the gauge's red zone uses the same rule). The bare head's limit is 25,
  so the Hard Hat gives the old bare 40 back. A pull over the clear band now
  knocks him out at the barrier or on the landing, in view, on 6 of the 16
  rows (stages 1 to 4 and the Greenhouse). On stages 5 and 6 the Heavy
  Coil's top pull clears with the stage's gear: there the too-hard band
  comes with a stronger coil. A full pull of a stage's own least launcher
  with the stage's own gear clears on stages 3, 5 and 6. With all the gear his arms are the weakest parts, and a
  too-hard hit on the bricks tears one off. The red zone stays for a
  launcher that is strong for the body's gear. The measures:
  `docs/worklog/opus-hurt-window.md`.
- **The hurt zone (2026-12-08).** The part of the pull where the launch
  itself hurts him is a fact of the kit: the launcher's tier sets the load,
  and the gear and the material set the limits. `server/range_launch.py`
  gives it. The load comes from the real sim: a tool launches each launcher
  tier with each material at three aim angles and at each pull, and keeps
  the top crush and the top stretch of each part that the launch causes
  (`tests/server/measure_launch_load.py` writes
  `server/range_launch_load.json`). The limits are the sim's own. The zone
  is where a load passes a limit. A test launches the real sim at both sides
  of the zone's edge. Three things read the zone: the gauge shows it before
  the release (section 8), Boop's face and the launcher's strain follow it,
  and the card's offers hold back a launcher that he cannot use (section 7).
  Body gear moves the zone up the pull. A stronger launcher moves it down:
  the fastest launch that leaves him whole comes from his gear, not from the
  launcher. The first full pull of the free Sling still hurts him (the
  owner's rule above). The gauge shows the zone before he releases, so the
  lesson comes before the knock-out and with no message.

## 6. The measures

- **Barrier:** the normal impulse of the whole body into its face, summed in
  each substep. It breaks in the substep where the sum reaches its need. Boop
  keeps the speed that physics leaves him.
- **Crush of a part:** the mean elastic energy of the part for each kilogram,
  as a moving mean over 3 ticks (50 ms), so that a spike of one substep never
  kills. Over the limit on the head, the torso or the pelvis: a knock-out.
  Over the limit on an arm or a leg: the limb pops. Bare limits (measured on
  the stand-in, `server/range_levels.py` PART_LIMIT_JKG): head 25 (40 before
  the hurt window of 2026-12-08), torso 70,
  pelvis 56, legs 26, arms 55 J/kg, times the gear factor.
- **Tear of a limb:** the stretch ratio of a limb bone, held for 2 ticks.
  Over 1.70 for an arm or 1.75 times the kneepad factor for a leg (dv): the
  limb pops.
- **In the air:** release is the tuck, a head-first dart along the velocity.
  Hold is the spread, belly and knees down, with high drag. So the pose sets
  which armoured part hits.
- On the real solver, the launch load, the contacts and the energy of each
  part come from the solver itself. The break of a barrier is a small switch
  on the host.

## 7. The pay (dv)

| Stage | Test Pay rate | First clear | Repeat clear |
|---|---|---|---|
| 1 | $12 | $50 | $5 |
| 2 | $16 | $80 | $8 |
| 3 | $26 | $130 | $14 |
| 4 | $42 | $210 | $22 |
| 5 | $66 | $330 | $35 |
| 6 | $100 | $500 | $55 |
| 7, the Brick Viaduct | $140 | $600 | $70 |

The Open Field has no goal. It pays for what the flight measured
(`server/range_flight.py`, the Field's `pay`): the distance in bands ($0.28
for each metre to 100 m, $0.15 to 300 m, $0.12 to 700 m, then $0.08) and the
airtime in bands ($0.50 for each second to 30 s, then $0.25). The first metres
pay most: a short hop pays, and a long chain does not flood the shop. A flight
that ends in a knock-out or a lost limb pays half.

- A failed run on a stage that is not cleared pays the rate times the share
  of the goal reached (0.25 to 1.0). A knock-out and a limb pop pay the same.
  A pull under 2 m pays nothing.
- The first clear pays 5 times the rate. Only a whole Boop clears a stage.
- A failed run on a cleared stage pays half of its repeat prize times the
  share.
- The log at the side names each pay: "first clear", "clear", or for a
  failed run the share of the goal's force that Boop gave ("64% force", the
  number of the card's "took 64%"). It never says "test pay".
- The card's Shop offer: the gear that answers a knock-out or a pop comes
  first also when the wallet does not hold its price yet, because the
  card's read-out shows the hurt part and its cover: the offer then
  shows the money still to go, not a cheaper buy for another part. A weak
  run's launcher comes first only when the wallet holds its price (else the
  next buy would be more than 3 runs away).
- The long courses are in the economy (2026-12-08). They use the player's
  own kit and they pay. The Open Field opens with the clear of stage 2 (the
  free Spring Cannon comes then): its row comes to the Stages list, and the
  card of that clear names it ("New in Stages: the Open Field."). The Brick
  Viaduct is stage 7: it opens with the clear of stage 6. Before that the
  server refuses them. The Glide Suit acts on the long courses only: the six
  short stages keep the flight that their windows were measured with.
- The card's offer names a buy that the next run shows: the answer to the
  failure, then the kit that the stage to play was built for (its
  `tests["kit"]`), then the cheapest. After a run on a short stage the card
  does not offer wings. A stage can name rows that the card does not offer
  while it is the stage to play (`offer_skip`): stage 2 names the Sling,
  because a stronger band flies over its skylight at the pull that cleared
  before. The Shop still sells it.
- The price ladder (18 buys, `server/range_progress.py` `KIT`): Hard Hat $12,
  Thick Band $45, Foam Pads $60, Heavy Coil $115, Puffy Vest $125, Giant Band
  $175, Crash Helmet $250, Spring Guards $290, Stunt Armor $345, Paper Wings
  $355, Super Coil $375, Long Band $450, Stunt Glider $480, Comet Coil $495,
  Comet Wing $620, and three dream items: Dome Helmet $880, Piston Guards
  $900, Shell Armor $950. (2026-12-08, part 3: the Comet Coil and the Comet
  Wing are new. The Stunt Glider was $760 and the dream items were $1000 to
  $1100: a larger sample of Field flights gave a lower pay for each run at
  the end of the track, so these prices came down to keep the rules below.
  Part 4: eight items of the track cost 4 % more, because the medals of the
  goal ladders now pay a part of the track.)
- Four rules that a simulated player proves
  (`tests/server/test_range_economy.py`, the model is
  `tests/server/range_economy.py`): a first-time player buys the first item
  after 1 or 2 runs. On the track a player buys an item each 1.7 to 2.9 runs
  (a run pays 35 % to 60 % of the next useful item). No item needs more than
  5 runs of saving, except the three dream items at 6 to 8 runs. A player
  with no skill growth clears all seven stages by buying. One more rule from
  before: a failed try on the newest stage always pays more than a repeat of
  an old one.
- The simulated player's table for the average player, 2026-12-08: 19 runs to
  the clear of the Viaduct with 11 buys, then the Field to the last buy at
  run 51. The scripted new player on the real sim
  (`tests/server/range_proof.py --part player`): six stages in 17 runs with
  8 buys, the first one after run 1. `python tests/server/range_economy.py --persona average` prints it.

### The shop (2026-12-08)

The owner: "i want a separate shop/item menu instead of just havign 2 things
popup ater every level". One screen that the player opens himself
(`client/src/range_shop.js`):

- Two ways in: the "Shop" button in the top bar (before a launch and after a
  run; a gold dot when the wallet holds the price of an item), and the Shop offer on the run
  card (it opens the shop on the offered item). Escape, "Close" or a press
  outside the panel closes it. The run card stays under it.
- All items in view by class: Launchers, Body gear, Flight gear (the Glide
  Suit: locked until a long course is open, with what opens it).
- **Each item is one shelf with three places (2026-12-08, the progression
  brief).** "Yours": the tier that he has on, with its picture and what it
  does. "Next": the one step to take, with its picture, what the next run
  shows in plain words ("22 m/s at a full pull: 22% faster than the Sling.",
  "His head gets 60% tougher."), and its price on the button. The button is
  gold when the wallet holds the price. Else the place shows the money still
  to go and a bar of how far he is. "Later": the tier after it as a dark
  outline with no name. The player sees one step to take and one step to
  want, never a list of all tiers. The last tier of a row has no "Later"
  place, and a row with its top tier on says "Top tier".
- **A launcher that his body cannot use yet (2026-12-08).** A play-through
  bought the Super Coil with the Puffy Vest on. The pull that worked (0.8)
  then knocked Boop out at the launch, and no launch was faster than before.
  The card and the shop now hold such a tier back
  (`server/range_progress.py` `launcher_use`). They hold a launcher tier when
  two things are true: the fastest launch that leaves him whole does not
  grow by 5 % with it, and his last pull is in its hurt zone. The gear that
  covers the part that gives out takes the tier's place on the card. The
  tier's "Next" place on the shelf says "34 m/s at a full pull. Buy the
  Stunt Armor first: his body cannot take a faster launch yet." The tier
  stays for sale. A tier that gives a faster whole launch, or more speed at
  his own pull, stays an offer.
  The card also offers each gear tier of the stage's kit that he does not
  own before a launcher: the body before the power.
- An owned tier that he does not wear is a small button under "Yours"
  ("Also yours: Hard Hat"). Gear's "Take off" is there too. The Spring
  Cannon's first tier shows "Free" behind a lock. A dream item has a "Dream
  item" mark.
- Each row has four tiers on its shelf: the Sling (Sling, Thick Band, Giant
  Band, Long Band), the Spring Cannon (Spring Cannon, Heavy Coil, Super Coil,
  Comet Coil), the Glide Suit (Bare, Paper Wings, Stunt Glider, Comet Wing),
  and each body gear (nothing, then three tiers). Each tier has its own
  colour on Boop or on the launcher in the play (amber, blue, steel, and
  violet for the two Comet tiers), and its picture in the shop has the same
  colour: a buy shows on the next run.
- A locked item shows a lock and what opens it: the Spring Cannon, "Free
  when you clear stage 2.". A launcher that the player owns shows "Use" from
  stage 3 (before a launch), or when he can pick it.
- The money pill in the shop's head.
- Buy and wear there: a buy wears the new tier (`range_buy`); an owned lower
  tier can be worn again (`range_equip`, docs/PROTOCOL.md section 10.3);
  gear's "None" takes it off. The worn tier is the kit's physics and its
  picture on Boop, and the save keeps it.
- The prices, the values and the ladders are the server's
  (`server/range_progress.py` KIT, one home). The layout is data
  (`range_shop.js` SHOP: the classes, their order, their rows and the
  words): a later study can change it with no change to the code.

### The goals (2026-12-08)

Four ladders of goals, each with four medals: bronze, silver, gold and
platinum. A medal pays money one time, with the run that earned it. All of it
is data (`server/range_goals.py` GOALS).

| Ladder | It reads | Bronze | Silver | Gold | Platinum |
| --- | --- | --- | --- | --- | --- |
| Distance | the distance of a run | 15 m | 30 m | 300 m | 800 m |
| Top force | the hardest hit of a run that he ended whole | 1,500 N | 5,000 N | 10,000 N | 20,000 N |
| Airtime | the time in the air of a run | 2 s | 8 s | 30 s | 70 s |
| Clean landing | clean landings in a row | 1 | 3 | 6 | 12 |
| Pay | | $3 | $8 | $20 | $100 |

- **Top force counts only when he stays whole.** A hit that knocks him out or
  tears a limb sets no record. The distance and the airtime of a hurt run
  count: he flew that far.
- **A clean landing** is a run that he ended whole and that got somewhere: a
  clear, or a flight of 50 m or more on a course with no goal (the Open
  Field). The ladder counts them in a row. A knock-out or a torn limb starts
  the row again. A whole run that is not a clear changes nothing. The best
  row and its medals stay. So this ladder pulls against Top force: a hard
  launch can set a force record, and it can end the row.
- **Why not "on his feet or on a mat".** That was the first plan. His soft
  body does not stand after a flight. A measure of "he sits up" (his up axis
  and his head over his hips) was true in 8 of 41 stage runs and in none of
  18 Field flights, and in the picture a Boop that it called clean looked
  flat on the floor. A mat is at three places only. A rule of "no warm part"
  was also tried: the launch push sets the load, so it is a rule about the
  pull, not about the landing. The row of clean runs is what a player can
  see: he is whole, the card says "Cleared" or gives the flight's distance.
- **Where a player sees them.** The Goals control in the bar opens the Goals
  page: each ladder with its four medals (his are in colour, the next one is
  pale with its value and its pay, the later ones are dark), his best, and a
  bar to the next medal. The landing ladder also shows the row that he has
  now. The Stages list ends with a strip of the top medal of each ladder. A
  press on it opens the Goals page.
- **The run card** shows each new medal of the run with its pay, and one line
  for the nearest next medal ("12 m more for the silver distance medal").
  The nearest is the ladder with the largest share of its step done. A
  ladder with no value yet is not named.
- **A new medal** puts a gold dot on the Goals control until he opens the
  page, and plays one short two-note cue (one cue for a run, after the
  clear's notes). The play space gets no text.
- **The pay is small on purpose.** A medal is news, not income. All medals of
  the track pay less than a tenth of the track's kit, so the rules of the
  simulated player hold (`tests/server/test_range_economy.py`). A medal is
  not part of "a run's pay" in the card's count of runs to the next buy.
- The save keeps the best of each ladder, the row now and the medals paid
  (`progress.goals`). A medal that the wallet paid never pays again.

### The payout as motion (2026-12-08)

When a run ends, its pay flies to the money pill as gold motes. Each part of
the pay leaves the place that earned it (`client/src/range_payout.js`).

| The pay | It leaves |
| --- | --- |
| The prize of a stage (first clear, clear, or the pay of a weak try) | the goal: the last goal that he met, or the goal that he hit hardest |
| The distance pay of the Field | the place where he landed |
| The airtime pay of the Field | the top of the flight |
| A distance medal, a landing medal | the place where he landed |
| An airtime medal | the top of the flight |
| A top force medal | the place of his last hit on a goal |

- **The larger share is larger.** A place sends more motes and larger motes
  for a larger share of the pay (12 px to 30 px). A larger pay sends more
  motes: 4 for a pay under half of the usual pay, 6 for a usual pay, two more
  for each doubling, 16 at most. A first clear sends 10 or more. A place
  always sends one mote or more.
- **The pill counts as the motes land.** Each mote carries a part of the
  cents. The parts add to the pay exactly. The pill makes a small pulse for a
  mote, and a large pulse at the end of a first clear.
- **A place off the page** (the top of a long flight) sends its motes from
  the edge of the page in its direction. A place on the page shows one soft
  ring when its first mote leaves. No mote leaves the page, and no mote goes
  over the bar before it comes to the pill.
- **It is short.** The last mote leaves 0.76 s or less after the first, and a
  mote flies 0.52 s to 0.9 s.
- **A click or a key ends it at once.** The motes go and the pill shows the
  wallet's money with no count. The press keeps its own job: R and Space
  start the next try in the same press. A held key (Space from the flight)
  does not end it. A buy while the motes fly also ends it.
- With "less motion" set in the system, no mote flies and the pill shows the
  money at once.
- No text and no number goes over the play space. The numbers are in the
  pill, in the card and in the log line of the bar.
- The numbers of the motion are data (`PAYOUT` in `range_payout.js`). The
  places are data too (`PLACE_OF_KIND`, `PLACE_OF_MEDAL`).

## 8. The screen, the camera and the controls

- No text and no numbers over the play space. Strain shows on Boop's own
  body: the part warms from 50 to 100 percent of its limit, and the gear
  sparks from 75 percent. The barrier carries its need and the best hit as a
  bar painted on itself.
- **The aim (2026-12-07, after the owner's play):** Boop flies along the line
  of the drag, always forward. A drag back (to the left) shoots against it,
  as a sling. A drag forward points where he goes. A drag within 15 deg of
  the vertical shoots up. A full pull is a drag of 37 percent of the page's
  height at 16:9 (`AIM.fullDragFrac`, `dragFullPx` in range_logic.js): 400 px
  at 1920x1080, 312 px at 1500x1190 and 266 px at 1280x720, in page pixels
  at every zoom, or the launcher's stroke on the screen when that is longer.
  A light (0.3), a middle (0.6) and a full pull lie 120 px apart at 1080.
  It was 16 percent of the width (307 px at 1920 wide), and the owner found
  the launch "tight" (2026-12-07: "not enough space to pull it back for
  power"). The pointer may leave the page during a drag: the canvas keeps
  the pointer until the button comes up. The pouch or the
  cannon's plate moves with the pointer along the drag's line and travels
  its whole stroke at a full pull. Before
  this (2026-12-07), the pouch followed the pointer 1 to 1, so a full pull
  was a drag of the stroke on the screen (130 px at 1920 wide), about 3.3
  times shorter than at part A, and the owner could not clear stage 1
  (docs/worklog/opus-range.md 20). So
  the power shows on the launcher: the sling's bands stretch and thin, the
  pouch with Boop travels back, the cannon's coil compresses. From 80
  percent of a full pull the bands warm toward red and tremble (the bands
  and the coil only: never Boop, the frame or the camera). Since 2026-12-08
  the strain follows the hurt zone of the kit (section 5): a little from 80
  percent, more over the risk part, and whole in the hurt zone.
- **The aim's arrow (2026-12-07, the owner's second play):** one solid
  white arrow with a dark rim and a clear head, from Boop along the true
  launch direction. It follows the true first metres of his path (the push,
  then the ballistic arc, `aimArrow` in client/src/range_logic.js), so it
  bends where the path bends, and it ends at the floor. Its length is the
  power: 0.5 m at the shortest pull, 2.4 m at a full pull in the play view.
  When the player zooms out, the arrow and its rim grow with the zoom, so it
  keeps its size on the page, and from 1.3 times the play view's width a
  white ring with a dark rim marks Boop (fully from 1.7 times;
  `BOOP_MARK`). At a pull of 0.6
  or more its first direction is within 4 deg of the real path.
- **The ghost of the last pull:** the arc of the last launch, in small
  plain dots, faint. It hides while a drag is live. Grey means that
  it was too soft. Red means that it ended in a knock-out or a limb pop.
  Green means a clear. It gives the player a reference to calibrate
  against, with no number.
- **The launch, in four beats** (2026-12-07). (1) *Seat:* from the first
  frame of a stage (and of each Again) Boop sits in the Sling's pouch, or
  lies head first in the Spring Cannon's trough, with a small bob. There is
  no stand beside the launcher and no hop. The seat needs only his body in
  the snapshot, not the part map: on the web preview the page connects
  while its worker still loads Boop, so the part map comes with the first
  `SCENE` (docs/PROTOCOL.md §10.2). Before this, the seat waited for the
  part map, and the owner saw Boop stand on the floor while he aimed.
  (2) *Pull:* the pouch, or the cannon's
  plate on its spring, draws him back along the aim. His body squashes along
  the pull and leans into it, and his face braces. A small worry grows with
  the pull. Fear starts where the risk part of the hurt zone starts, and it
  is whole in the hurt zone (section 5). With gear that takes a full pull he
  stays calm at a full pull. (3) *Release:* the server
  starts the launch from that same seat, so there is no jump. The plate's
  push is a real contact, and a full pull's knock-out comes 0.03 to 0.07 s
  after the release (the stars at once). The pouch stays behind him through
  the stroke, then whips past the fork and settles. The cannon recoils on its
  post and puffs smoke. (4) *Flight:* his own body from then on. Beats 1 and
  2 are drawn (a render transform of the body). Beats 3 and 4 are the
  physics.
- **No motion that can cause nausea.** A stage opens on one still frame of
  the whole rig for 1.0 s (dv), then a cross-fade of 0.25 s to the still view
  at the launcher, at the stage's start zoom (below). No pan and no zoom. A click or a key skips it. `Tab`
  shows the still overview again. While Boop sits in the launcher the view
  moves only when the player moves it (the planning view, below). A small
  chevron with a ring at the edge, in the goal's colour, shows the direction
  of the next goal and how near it is, when the goal is out of the view.
- **The play view is 10 m wide** (2026-12-07, the owner: "camera needs
  zooming out"; `VIEW_M` in server/range_levels.py), 5.625 m high at 16:9.
  Boop (0.39 m) stands about 75 px tall at 1920x1080, 58 px in a window
  1500 px wide and 50 px at 720p. It was 6.8 m (110 px at 1080p), and the
  stage 1 door, 8 m out, did not show from the launcher. The launcher sits
  at 30 percent of the width (`LAUNCHER_FRAC`: 3 m from the left edge, never
  less than 1.0 m). Boop's seat (0.4 m over the launch point) sits a full
  pull's drag plus 5 percent of the page's height over the bottom (`seatUp`:
  0.42 of the height on a page of 16:9 or wider), so that a full pull back,
  back and down, or straight down from Boop ends inside the page: at
  1920x1080 176 px from the left edge and 54 px over the bottom, at 1500x1190
  138 px and 59 px, at 1280x720 118 px and 36 px (2026-12-07, the owner:
  "not enough space to pull it back"). This puts the ground line as low as a
  full pull down lets it: 87 px lower than before at 1920x1080 (the launch
  point was at 43 percent of the height, `LAUNCHER_UP`), and the lower part of
  the page shows more of the stage and less near ground. Before that, the launcher sat at 16
  percent with the floor at the bottom, and a full pull back ended at the
  page's left edge. The camera stands 20 percent of the view's height over the view's
  centre and looks level through a shifted lens (`LENS`), so the frame on
  Boop's plane stays the same, the lane shows from about 1.5 m up, and the
  horizon stands at 70 percent of the height. The width is fixed, so a
  taller window shows more height, not a larger Boop.
- **A stage opens at its start zoom** (2026-12-07): a new player sees Boop,
  the launcher and the stage's first goal with no wheel. The start zoom is
  the play view scaled round Boop's seat (Boop, the launcher and a full pull
  keep their place on the page), just wide enough that the first goal (the
  goal with the least x, its near 4 m: `START.seenM`) shows with 6 percent
  of the view to its right and over it under the band (`startZoom`). The
  zooms: s1 1.27, s2 1.85, s3 2.45, s4 1.90, s5 3.77, s6 1.59 (the same at
  1920x1080, 1500x1190 and 1280x720: the goal's distance sets each one).
  Boop then stands 59, 40, 31, 39, 20 and 47 px tall at 1920x1080. The
  closest view is still the play view, one wheel notch at a time. After the
  wheel, the zoom is the player's own (the planning view, below).
  *The cap* (2026-12-08, the orchestrator's decision: Boop at 20 px on stage
  5 is worse than a goal one pan or one wheel notch away). The start zoom is
  at most 2.0 (`START.capZoom`): Boop is at least 38 px at 1920x1080. Stages
  3 and 5 open at the cap (the zoom that shows the goal, `fit`, stays in the
  frames); 1, 2, 4 and 6 keep theirs. Where the cap hides the first goal
  (`goalHidden`), the way to it shows with no text over the play space:
  the goal sign at the page's edge, the edge tab on the goal's side pulses
  once when the stage is open to play (after the intro; 0.9 s, none with
  reduced motion), and the course map in the top bar shows the stage with
  its goals marked (a ring, filled when met). Stage 3's bell is one wheel
  notch away (2.0 to 2.4); stage 5's shutter is one pan away (the right key
  for 0.75 s). The long courses open closer still (below), with the same
  pulse.
  *The short stages* (2026-12-09, ship-3-ui: Boop was about 20 px tall in
  the flight and the lower half of the page was grass). A stage with no
  course map (`shortFrames` after `stageFrames`): in the flight its floor
  stands 17 percent of the height over the bottom, as on a long course
  (`longFlightHome`), on the follow's spring (no zoom, no jump). A stage
  whose start is at the cap opens at `courseZoom`: the course's whole
  height fills that flight view under the band, at least the play view and
  never wider than the cap. A stage whose start shows its goal keeps it. At
  1920x1080: stage 3 opens at 1.42, stage 5 at 1.66, the Float and the Long
  Hall at 1.22 (Boop 1.64 times as large as at the cap). The Rampart, the
  Updraft and the Greenhouse stay at 2.0 (courses 9 to 11 m tall).
- **The side scroll in flight** (2026-12-07). The view follows Boop sideways
  for the whole flight: he stays at about 30 percent of the width, with a
  lead of 0.04 s of his speed (0.45 m at most) in front. The scroll goes
  forward only; a rebound of less than 1.5 m holds the view, and a stop does
  not turn it back (it stays when it stops up to 0.3 m past its aim, or
  anywhere while a wall is ahead; a longer overshoot with no wall, a dead
  stop from a high speed, settles back in one slow move). Before a wall
  that he will meet within 0.5 s, the view eases to a stop so that he meets
  it at 55 percent of the width, with room for the rebound. The height
  follows only when his path would leave the top of the play space, and comes
  down before he lands; the floor frame is the lowest it goes. The follow is
  a damped spring with feed-forward. Its acceleration stays under 150 m/s^2
  on each axis (600 m/s^2 for the edge guard) and follows its command with a
  lag of 0.015 s (no step). An edge guard
  brakes or speeds the view, when he closes on an edge, so that his centre
  stays 0.5 m inside the sides (more in front of him at speed), 0.45 m under
  the top band and 0.3 m over the bottom; while a wall is ahead, his reach
  ends at its face. The view's size never changes: the flight keeps the
  width that the player chose with the wheel (the planning view, below), and
  the release does not change the scale. A cut (a new stage,
  Again, the overview, a launch from a moved planning view) hides under a
  0.12 s fade.
- **The long courses: Boop is the star** (2026-12-08). The Brick Viaduct
  and the Open Field are 165 m and endless. Before, the Viaduct opened 98 m
  wide and the Field 67 m: Boop was a few pixels, and a hurt Boop at rest
  was about 12 px. The rule stands: nothing zooms, shakes or rolls by
  itself, and a zoom from the wheel is the player's. Now (`LONG` in
  `range_logic.js`):
  - *The start:* a long course opens at stage 1's start zoom at most
    (`longFrames`): Boop is as large as on stage 1 (about 12.7 m wide at
    1920x1080). The far goal shows on the course map in the top bar, by the
    edge tabs, the pan and the wheel.
  - *The flight:* the player's zoom stays. The floor stands 17 percent of
    the height over the bottom (`longFlightHome`: no pull needs the room
    under him in the flight). The lead grows with his speed: 0.07 m for each
    m/s, at most 16 percent of the width (Boop at about 16 percent of the
    width at 25 m/s), eased in over 0.5 s and out over 0.6 s, so the release
    has no jerk. On a long course the edge guard lets the view catch up the
    distance that it lost at the launch (`keep.catchUp`): before, Boop stayed
    at 38 percent of the width. The short stages keep the full guard, which
    stops a turn of the view at a rebound. The height follow uses his own
    smoothed vertical acceleration (`gEff`, upward to 0.5 g at most) in
    place of g: in the fan's lift the view held him at the top edge.
  - *After the run:* when he is slower than 2.5 m/s, the view settles on him
    in 1.2 s (`RestSettle`): his x in the middle of the width, his centre 38
    percent of the height over the bottom, at the player's zoom. The path is
    a minimum-jerk curve that goes on from the view's own place, speed and
    acceleration and ends at rest on him (a spring came back 0.2 m). The
    player's pan holds it; after the pan the settle starts again from where
    the view is.
  - *One distance:* a hurt run on a long course ends where the limp body
    rests (at most 14 s after the break), not 1 s after it. The Field's bar
    shows the flight's farthest point, and after the run the run's own
    distance (the card's). The Field's best is set at the end of a whole run
    only: a knocked-out or torn Boop sets none. The Field's window of
    sections also slides after the run.
  The short stages open at most at 2.0 (the cap, above);
  `tests/e2e/range_long_shots.py` play C shows stages 3 and 5 at the cap.
  *What lies on the lane shows* (2026-12-08): a piece with no collider is
  flat on the lane. At 595 m a limp Boop lay inside the plain fan's housing
  (a box 0.22 m tall across the lane: the server's fan is air only). The
  look's dressed fan is a flat grate, and now the plain fan is too. A limp Boop
  over the middle of a fan hangs in its column until the run ends (14 s
  at most); the view settles on him there. Play D shows both.
- **The flight camera is smooth by design** (2026-12-07). Two parts make it
  so on a slow page and a late server too. (1) *Boop's motion for the
  camera* (`BoopTrack` in client/src/range_logic.js): his place is his drawn
  place, but his speed comes from the snapshots' own sim times, each
  snapshot once, at the server's pace (sim time over wall time across the
  last 1 s of snapshots). A page draws the snapshots as they come, so a late
  tick holds his drawn place for a frame or two and then jumps. A speed
  from frame to frame then falls to zero and spikes, and the view shook.
  At half pace he shows at half speed and falls at g/4 on the screen. (2)
  *A dead band on the height* (`FOLLOW.deadM`, 0.15 m): the height's
  target moves only where his predicted place pushes past the band, so it
  goes one way at a time. It turns back only after a whole band (0.3 m), and
  not within 0.5 s of its last turn (the proof's shake is two turns in
  0.4 s). The edge guard does not wait for it. (3) *The height does not
  turn back* at the top of a lob: a held target that lies behind the view's
  last way (the feed-forward carried the view past it) stops the view
  there in 0.05 s, and it stays while the target holds. Only the edge
  guard and the floor frame's brake may turn it. (4) The look-ahead puts
  the top of his path at most 0.72 of the play space over the bottom
  (`FOLLOW.riseUnderBandFrac` under `bandHigh`). Over that line the band
  took over at the top of his path and pushed the stopped view up again: a
  turn (the start zoom's low floor put the line at 0.8). The kept test
  (`tests/e2e/test_range_logic.mjs`, "real flights at a page's frame
  rates") replays 18 recorded flights (walls, rebounds, knock-outs) with the
  page's timing: 60, 30, 16 and 10 frames a second (each frame 0.8 to 1.2
  of the mean, the main thread busy 85 percent of a frame under 55), a slow
  tick of 60 ms at each contact, slow ticks of 35 to 105 ms every 12 to 42
  ticks, and a server at half pace, at 1280x720, 1920x1080, 1500x1190 and
  2000x994, three seeds each, at zoom 1 and at the stage's start zoom. No
  shake in x or y, no zoom, the acceleration
  under 600 m/s^2, and Boop's centre 0.34 m or more inside the frame (the
  floor: 0.25 m). With his speed from his drawn place frame to frame (the
  page's path before), the same replay shakes in 5 of the 13 cases, and
  his centre leaves the frame in 3 of them.
- **The backdrop scrolls in layers** in Boop's craft-studio look: birch posts
  every 5 m just behind the lane (a pennant every 25 m), with a tick for each
  metre of height; craft cut-outs 40 m back; paper clouds and one hill strip
  110 m back; the lane's boards every 1 m. Each layer recycles a fixed pool
  of pieces round the view, so a stage of any width costs the same. The far
  plane moves with the view's distance.
- **The frame.** A solid band at the top holds the page's bar, the stage,
  the launcher and material picks, the money and its newest pay line. The
  frames keep the rig and Boop under it, so no control hangs over the play
  space. The run card (340 px, 400 px with rows of the read-out) opens on the side away from Boop and from
  the goal that he hit last. The posts' height ticks and the lane's 1 m
  boards show a high lob's height and a fast flight's speed, with no
  numbers.
- **The planning view** (2026-12-07, before a launch): the player looks
  over the stage. A drag in open space pans, and the stage stays under the
  pointer. The wheel zooms round the pointer, from the play view out to 1.6
  times the whole stage, and wider for a tall stage, so that the stage's top
  and 1 m of air over it show under the page's band (`planWMax`). The wheel also
  zooms while the button is held in the aim: then it zooms round Boop's seat,
  so Boop and the launcher keep their place on the page and a full pull
  keeps its room, and the aim does not change (the drag is in page pixels).
  The zoom is the player's own: "Back to Boop", the release, the flight and
  Again keep it, and the camera never zooms by itself (2026-12-07, the
  owner: "need to be able to zoom out more when im launching"). A new stage
  opens at its own start zoom (above). A/D, W/S or the arrows pan (90 percent of the view's width a
  second). Space or the button "Back to Boop" (in the top band; it shows
  only while the view is away) brings the view back to Boop at the player's
  zoom, and so does the first
  press on Boop or the launcher. Only the player moves it. The wheel, the
  keys and the way back ease in and out with a critically damped spring
  (95 percent in 0.4 s, no overshoot). It never rolls, it never goes under
  the floor frame, and it shows at most 0.5 m past the stage's ends and its
  top (`PlanView` in client/src/range_logic.js). A launch before the view
  is back cuts to the play view under the 0.12 s fade. The cursor says what
  a press does: a hand over Boop and the launcher, the four arrows in open
  space. Before this, a drag anywhere aimed. That rule is gone: one gesture
  has one meaning (the owner's "zero confusion" rule), and a pan needs a
  free drag. A press aims when it lands within 0.7 m of Boop's centre or of
  the launcher's seat (134 px at 1920 wide, 1.8 times his height), and
  never under 56 px when the view is zoomed out.
- **The pan left and right** (2026-12-08, the owner: "camera needs to be
  able to pan left and right in circumstances where its appropriate"). He
  did not find the pan, or it did nothing when he wanted it: the keys
  panned only before the aim, nothing panned after the run (where a player
  looks back at the launcher or on to the goal), at stage 1's start view
  the left end of the stage already held the view, and nothing on the
  page said that there was a pan. Now the player pans in each state where
  he wants to look (client/src/range_pan.js):
  - before the aim: as above (a drag in open space, the keys, the wheel);
  - during the aim: A/D, W/S or the arrows. The pull is a drag in page
    pixels from the press, so a pan does not change the pull or the
    angle, and the launch is the aim that he holds;
  - after the run (Boop has stopped and the run card shows): the keys and
    a drag in open space move a look over the flight camera's last view
    (`LookPan`), in the same limits and with the same spring. The card
    keeps its side while he looks;
  - in flight the camera follows Boop: no pan.
  A soft tab with a chevron (no text) stands at the left and the right
  page edge while there is more stage to see that way (more than 1 percent
  of the view's width). A press and hold pans that way, as a held key.
  During the aim the tabs show dim and the keys pan. "Back to Boop" in
  the top band shows while the view is away, before the launch and after
  the run. It is the one way back (Space too, before the launch: after the
  run Space is the card's). The pan is the player's hand only: it eases,
  it never rolls or zooms, and it stays 0.5 m past the stage's ends.
- **The aim gauge** (2026-12-08, the owner: "add a UI mechanic to indicate
  the relative angle and power generated for the launch device so its
  visual"; client/src/range_gauge.js). While he pulls, two marks stand at
  the launcher, the same size on the page at every zoom (a radius of 0.11
  of the page's 16:9 height: 119 px at 1080): a dial (an arc from flat to
  straight up, under flat for the cannon, a tick each 15 deg, the
  launcher's own aim range solid) with a needle at the aim's angle, and a
  meter behind Boop (over the hand's path) that fills with the pull. The
  share under the least pull that fires is shaded, a cap marks the top (a
  full pull: the launcher's own limit), and the fill warms over the last
  fifth, as the cannon's coil and the sling's bands do. The last shot's
  angle and pull stay as a ghost mark on both, in its result's colour,
  until the stage or the launcher changes. The marks have no numbers: the
  top band shows the angle and the pull in percent, and the last shot's,
  small. The gauge reads the aim that the arrow draws and that the server
  launches: it computes no second value.
- **The hurt zone on the gauge** (2026-12-08). A play-through found that a
  full pull knocked Boop out in the launcher with each launcher, and that
  nothing showed the limit before the release. The meter now shows the zone
  of the kit that he wears (section 5, `kit.launch_zone`): a red hatched
  collar on the part of the pull where the launch itself hurts him, and an
  amber collar on the part before it, where a part of him passes 75 % of
  its limit. A line marks the zone's edge. The fill is chalk under the zone,
  warms over the risk part, and is red in the hurt zone. The zone follows
  the aim's angle. Body gear moves it up, a stronger launcher moves it
  down, and a launcher that leaves him whole at a full pull has no red part
  (it keeps the cap). No text and no number is on it. The last shot's mark
  stands at the pull that gives the same launch speed with the launcher
  that he has now: after the buy of a stronger launcher the mark moves
  down, and the speed that worked is where the mark is.
- **Controls:** press on Boop or the launcher, drag, and release to fire
  (the aim above). A press in the stage intro skips it. A right click
  cancels. Before a launch: drag in open space, the wheel, A/D, W/S, the
  arrows or an edge tab move the view, and Space or "Back to Boop" brings
  it back (the planning view above). During the aim the keys pan. After
  the run the keys, a drag or an edge tab move the look, and Space or
  "Back to Boop" brings it back: while the look is away, Space is "Back to
  Boop" (its key shows on that button), and the card's buttons show R and
  Enter (2026-12-08, the playtest: Space under a panned card started the
  next stage). In the air: hold the left mouse button or Space to
  spread, release to tuck.
  Keys 1 and 2 or a small icon pick the launcher, from stage 3. Four colour
  swatches pick the material, from stage 5. Space, Enter or R is "Again" or
  "Next" on the run card (Space only while the view is on Boop).

## 9. The three proofs before the owner plays (at 1280x720)

1. **Window, fairness and economy, by script.** On each stage: a weak launch
   fails safely. The right launch clears over a measured band of pull (the
   target is 20 percent or more, the measured band is recorded). A launch
   that is too hard or has no armour gives a real knock-out or limb pop and
   still pays. **A too-hard pull fails** (the owner's "too hard and he just
   dies"; since the hurt window of 2026-12-08, section 5, it fails at the
   barrier or on the landing, and a full pull of a stage's least launcher can
   clear). Before the hurt window, **a full pull always failed**: with each launcher that the stage lets the player pick, at the
   best tier that a player can own on that stage and with the gear that the
   scripted player owns there, a full pull gives a knock-out or a limb pop by
   a real contact (the launch load, the hit, or a hard surface behind the
   goal) at the stage's angle and still pays; a full pull clears at no angle
   of the launcher's range. **Aim counts:** at the right pull a stage clears
   over about half of the launcher's aim range or less (the sling 0 to 85
   deg, the cannon -30 to 45 deg, in steps of 5); the measured aim band is
   recorded. The max-gear player at the end of the track may clear old stages
   with ease (the power growth). A scripted new player clears the six stages
   with each buy at most 3 runs away and no gain from an old stage (both pay
   rules). **The time rule is the real check** (orchestrator, 2026-12-07):
   its runs take 7 to 10 minutes at a person's run time of 27 s, so 16 to 22
   runs. 27 s is a design value (the design's trace) until a person is
   measured; the owner's play gives the real one. The script's own clock is
   a record only: it reads nothing and learns the angle at once (13 s a run).
2. **Readability and comfort, automated.** 0 console errors. 60 frames a
   second on the stand-in. Boop 0.9 of his standing height at the play
   view's scale over the view's zoom or more in flight (45 px at 720p,
   67 px at 1080p at zoom 1), and 0.95 to 1.16 of it standing (48 to 58 px
   at 720p, 71 to 87 px at 1080p at zoom 1). At each stage's open: its
   start zoom, and its first goal in the view, or (a start at the cap) the
   goal past the right edge with the goal sign, the right edge tab after its
   pulse and the top bar's map. No text over the play
   space. No shake, roll, zoom or pan by itself (the distance holds within
   each launch; each stage opens at its own zoom). Each buy shows on Boop at
   the next launch. The ghost of the last pull shows on a retry. Each
   barrier break throws 18 to 24 chunks. The Spring Cannon's breech shows.
   The run card never covers Boop. Boop sits in the launcher's seat before
   each launch. The follow's acceleration stays under 600 m/s^2.
   **The seat proof** (`tests/e2e/range_seat_proof.py`, 2026-12-07) reads
   the drawn pixels, because proof 2 reads the page's own state and was
   blind to the owner's fault. It runs in a headed Chrome on the real GPU,
   on a fresh web preview build by default, and enters as a player: the
   Room, each of the four materials, then the Range. It turns the wheel up
   to the play view (zoom 1) first. For the Sling (stage 1)
   and the Spring Cannon (stage 3) it finds Boop's drawn pixels (a picture
   with him and one without him) and asserts: at rest he covers the pouch
   or the plate; at a light, a middle and a full real drag he moves back
   along the drag by the pull times the pouch's travel on the screen
   (within 0.15 of that travel plus 6 px), and the page's aim is the drag
   that was made; the bands run from the fork tips and stretch; the plate
   moves with the pull; after the release his drawn body is not behind the
   full draw. **The drag proof** (`tests/e2e/range_drag_proof.py`) plays
   proof 1 by hand: through the Room with each material, each stage with
   the scripted player's kit, real drags back along the stage's angle from
   a pull of 0.40 up. It requires a clear on every stage and a clear band
   of at least 30 px on the screen, and it records each band.
3. **The grin check.** A recording of 60 to 90 s with sound, over stages 1,
   2, 3 and 6. If it does not make the viewer grin in 10 seconds, tune the
   squash, the debris and the sound before the owner gets it.

## 10. Not in this slice

More wings and their big walls, the catapult arm and the room's tools as
launchers, spikes as hazards, more gear with real trade-offs, challenge
rigs, low gravity, a fresh track for the launch count, and "build your own
rig" from the shared pieces.

The discussion itself is in the private notes:
`.local/research/range-design/01` to `04`.

## 11. The Far Field (2026-12-09)

The Open Field is now the Far Field: the place where distance goes absurd.
The way to get far is Boop's soft body. The code is `server/range_far.py`
(the rules and all numbers), `client/src/range_far.js` (the layout, the
camera and the stretch) and `client/src/range_far_view.js` (the pictures).
Each number below is a design value (dv). Each decision and its reason is in
`docs/worklog/far-field.md`.

### The ground

The first 120 m are the launch yard of before. Then the ground is a row of
bands, a "lap". The first lap is 400 m long. Each next lap has the same
bands and is two times as long.

| Band | Share of the lap | A limp or tucked Boop | A tense Boop |
|---|---|---|---|
| Pond | 0 to 16 % | The water takes him and he stops. | Flat and faster than 8 m/s, he skips like a flat stone. |
| Trampoline meadow | 16 to 30 %, 74 to 84 % | A high bounce. | A bounce higher than his fall. |
| Ice sheet | 34 to 62 % | A long slide. | A low skip. |
| Jelly hills | 62 to 74 % | He goes through with a wobble, and no fall hurts him there. | The same. |
| Turf | The rest | A dull bounce and a short slide. | A fair bounce. |

Spread (Space) also counts as flat on the pond. The material acts through
its own restitution and friction: Rubber bounces more, Jelly slides more.

The yard is a lawn from 6 m on (2026-12-09). A lawn is soft: it takes 55 %
of the speed of a touchdown with no hurt, and it gives 80 % of that back
after the squash. Reason: the first flight of a new player with no key was a
knock-out (head) at 15 m to 49 m in 10 of 18 launches. With the lawn, 18 of
18 end whole. The length of a flight stays: 23 of 24 measured flights of the
weak kits are within 4 m of the flights of before, and one is longer.

### The three body moves

- **Spread** (hold Space): a sail. As before.
- **Tuck** (release Space): a dart. As before.
- **The ball** (hold A, 2026-12-09): the pose of the stages (section 12),
  for a player who owns the Ball. A touchdown with the key held is a pop:
  the band's best spring back, 3 m/s more from his own body, and only 35 %
  of the ground's drag. So a chain of pops keeps the speed that a chain of
  plain bounces loses. The pop has no moment to hit: the key is down, or it
  is not. The pop gives its full 3 m/s from a forward speed of 8 m/s and a
  share of it under that: a chain ends when his forward speed ends. The lawn
  gives a pop too. The jelly hills give none. The price of the ball: a ball
  is stiff, so it does not spread while the A key is down. So he glides or
  he bounces, and the player chooses when he changes.

The chips "Space Spread" and "A Ball" at the top bar light while a key is
held. A chip shows for a pose that he owns.

### The air

- **The wind over the field.** Above 60 m the wind blows along the field. It
  grows by 1.5 m/s for each metre up to 100 m (60 m/s there), and by
  0.55 m/s for each metre above that. A spread Boop takes its speed. So
  height is speed. The wind sinks at 7 % of its speed, so a fast ride is a
  short ride and each ride ends on the ground. The wind is a gust: it blows
  in full for 60 s after the launch and dies in the next 30 s (the wind's
  lines go with it). A typical flight lasts 50 s with the Hop Rail, 75 s
  with the Zip Rail and 95 s with the Sky Rail (see "The length of a
  flight").
- **Updraft chimneys.** One in each lap, 52 m wide, over the start of the
  first meadow. It lifts a spread Boop to about 220 m.
- **Stretch catchers.** Three tall rubber bands in each of the first five
  laps (the last one stands 11.2 km out), each between a balloon and a
  weight. A band catches him one time in a flight, stretches
  him and flings him on and up at 27 degrees. The fling is 26 m/s in the
  first lap and 1.7 times as much in each next lap. A tense body gets all of
  it. A limp body gets 72 %. The Band Crew makes the bands stronger (see
  "The Band Crew").
- **Thin air.** Above 400 m the air gets thin, and he keeps his speed.
- **The wind pins his arms** above 46 m/s of air speed, so a spread does not
  tear them off.

### The launch rails

A rail is a ramp after the launcher, along the aim. It carries his whole body
evenly to a multiple of the launch speed. The launcher's own push does not
change, so the same pull gives the same launch and the gauge's zones stay
true.

| Rail | Price | Length | Speed at its end |
|---|---|---|---|
| Hop Rail | $240 | 120 m | 1.45 times the launch speed |
| Zip Rail | $420 | 240 m | 2.4 times the launch speed |
| Sky Rail | $640 | 420 m | 2.6 times the launch speed |

### Survival

His limits do not change. A flat skim, a slide, a meadow and a jelly hill do
not hurt. A hard touchdown on turf or ice hurts as on each stage. A fall that
would meet the ground faster than 38 m/s is a knock-out with any gear. A
flight that ends in a knock-out or a lost limb pays half and sets no record.
The page shows it on his body, as on each stage.

### What the player sees

- **The stretch.** From 45 m/s his drawn body is longer along his path and
  thinner across it, up to 2.15 times at 420 m/s. A catch stretches him
  more. A touchdown sends a wobble through the stretch. The solver's body
  keeps its true shape.
- **The camera.** He keeps one place on the page. The view grows smoothly
  with his speed and his height, up to 8 times the play view. It never
  shakes, never rolls and never pushes in.
- **His size on the page.** The distance comes from his soft body, so his
  body must show. In flight his picture keeps its size on the page: 170 px
  of a page 1920 px wide in each view up to 4.5 times the play view, and
  125 px in the widest view. At rest he has his true size (77 px), and the
  growth comes in up to a speed of 9 m/s. Only the picture grows: the
  solver's body, each contact and each measure stay true. Near the ground
  the growth is about a point under him, so a grown Boop stands on the
  ground. High up and on a rail it is about his centre. A lost limb and the
  drops have the size of his picture. His mesh has no impact hold in
  flight on the Far Field: the solver's frame moves on at his speed.
- **TENSE on him.** The player sees the state on Boop, with no text. He
  holds his breath: his skin flushes from pink to red, and his whole body
  puffs by 14 % with one overshoot. On his face his eyes shut tight
  (`> <`), his brows come down, his mouth is small and shut, his cheeks
  puff, and he shivers. The skin and the puff show the state when his
  helmet or a turn of his body hides his face. The look follows the
  server's TENSE value.
- **Landmarks.** A cone at 100 m, a spring at 250 m, a donut at 500 m, a
  rubber duck at 1 km, a stack of pancakes at 2.5 km, a lamp at 5 km,
  a moon at 10 km, a cheese at 25 km, a ring world at 50 km and a golden
  Boop at 100 km. Each one is larger than the one before. From 1 km on they
  are 200 m to 680 m tall and stand on the horizon, far behind the lane, so
  he sees them from each height.
- **The sky.** Cloud decks at 150 m, 500 m, 1.5 km, 4 km and 9 km, lines of
  wind, and a quilt of fields far below.
- **The read-out** at the top bar: the distance ("870 m", then "2.31 km":
  whole metres first, so the read-out and the run's card give the same text),
  the height when he is high, and a strip that shows the bands, chimneys,
  catchers and landmarks that come.
- **Marks on the ground.** A skid leaves a row of marks. A touchdown leaves a
  ring or a splash.

### The pay and the medals

The Far Field pays for distance and airtime in bands (`server/range_flight.py`).
The first 700 m pay as on the Open Field of before ($106). Each next
kilometre pays little: 3 km pays $111, 10 km $115 and 30 km $121. Past 30 km
a kilometre pays 1 cent. The time in the air pays $0.50 for each second to
30 s, then $0.02. So a flight with a rail pays $88 to $130. Reason: a dream
item must take 6 to 8 runs of saving at the end (the rule of the shop,
section 7). So the money is almost flat, and the far distances have a reward
of their own: the Band Crew. The goals have a fifth track, "Far Field", with
medals at 1 km, 2.5 km, 10 km and 15 km ($20, $40, $50, $60). The last two
need the Band Crew. No buy makes the next try worse
(`tests/server/range_economy.py`).

### The Band Crew

The reward of the far distances is not money. Each flight on the Far Field
adds its distance to an odometer (a flight that ends in a knock-out or a
lost limb adds half). The odometer pays the Band Crew, the people who string
the stretch catchers. The crew has three levels, at 40 km, 120 km and 250 km
on the odometer. The player buys nothing and picks nothing: a level comes
with the run that reaches it, as a line on the run's card.

Each level:

- makes each band of the far laps (from the fourth lap, 2.9 km out) fling
  him 10 % harder,
- makes each band that he hits worth 3 s more of the gust (to 100 s of gust
  at most), so the player aims at the bands,
- strings the catchers of one more lap (out to 25 km, 51 km and 102 km), in
  a new colour.

The harder fling is for the far laps only (2026-12-09). With a harder fling
at each band, a near band threw him over the next ones, and a flight at
level 3 was less than half as long as the same launch at level 2 (8.0 km to
3.9 km, and 11.1 km to 4.0 km, of 12 launches). The bands of the first three
laps are now the same at each level.

Measured with the Sky Rail, 30 launches at each level (three kits, two ways
to fly, five pulls, `tests/server/far_crew_proof.py`):

| Crew | Distance | Mean | Middle flight | Time of a flight |
|---|---|---|---|---|
| 0 | 4.5 km to 9.7 km | 7.5 km | 7.9 km | 69 s to 184 s |
| 1 | 4.5 km to 10.7 km | 8.1 km | 8.1 km | 72 s to 161 s |
| 2 | 4.5 km to 16.1 km | 10.5 km | 10.5 km | 63 s to 209 s |
| 3 | 4.5 km to 17.3 km | 12.1 km | 12.9 km | 82 s to 218 s |

The mean and the middle flight go up with each level. One launch can still
be shorter at a higher level: in 12 of the 90 pairs of one launch at two
levels, by 32 % at most. A chain of catches is not stable against a small
change, so no rule can give "never shorter". Three of the 60 flights at
levels 2 and 3 end in a knock-out (head).

So the moon at 10 km and the last two medals belong to the crew. The run
card shows the odometer and what is missing for the next level after each
Far Field flight. The Goals page has a row for the crew. The model of the
shop (`tests/server/range_economy.py`) flies with no crew: the crew changes
the distance, and the distance changes the pay by less than $1.

### The length of a flight

A flight with one key held must not be long. Measured on 96 flights with
the first wind, half of the flights with the Hop Rail were longer than
101 s, and half of the flights with the Sky Rail were longer than 148 s (to
252 s). The wind now is strong where the Hop Rail puts him, sinks faster and
dies sooner. Measured again on 96 flights (ten kits, two ways to fly):

| Rail | Distance | Time of a flight | Middle flight |
|---|---|---|---|
| Hop Rail | 0.5 km to 3.5 km | 23 s to 122 s | 49 s |
| Zip Rail | 1.0 km to 5.1 km | 27 s to 116 s | 74 s |
| Sky Rail | 3.3 km to 8.3 km | 53 s to 117 s | 95 s |

A flight with the Band Crew at level 2 or 3 is longer (2 to 3.5 minutes).
It has 6 or more band hits, and each hit is worth wind time.

### The moving frame

The solver keeps `f32` positions, so the body stays near its origin: past
1,100 m it moves back by a multiple of 512 m, and a `f64` origin keeps what
was taken (`docs/PROTOCOL.md` §10.9). The move changes no bit of his shape
and no velocity. The physics is the same at 100 m and at 100 km.

## 12. Boop acts (2026-12-09)

The player plays the body in the air and at the hit. The design values and
their measures are in `server/range_acts.py`. The records are
`docs/worklog/boop-acts.md`, `boop-acts-2.md` and `boop-acts-3.md`.

The owner's rules of 2026-12-09 hold here:

- **The skill is the choice.** No pose has a moment to hit. A window of a
  quarter of a second was frustrating, and it is gone.
- **Input in flight is a core part.** When the player holds a pose, and for
  how long, changes the flight in a way that he sees.
- **Each pose has a price.** No pose is right for the whole flight.
- **The poses are unlocks.** A new player has the pull and the aim, and
  nothing else.

### The four poses

One key for each, held. With no key he is the body of before: a tuck in the
air. A held pose has a plain physical meaning.

| Pose | Key | What it does | Its price |
|---|---|---|---|
| Spread | Space | A sail. The air carries him, and a fan lifts him. | He is slow, and a flat body is frail at a hit. |
| Ball | A | A small ball (0.27 m against 0.42 m). He bounces off each thing that he hits: the pop. | He bounces away from where he hit. He hits the goal no harder than a soft body. |
| Brace | S | Rigid and straight. He stops dead and his hit counts 2 times on a goal. | His head takes the hit: about 2 times the hurt of a soft body. He does not bounce. |
| Balloon | D | He puffs up and floats (section 13). | His lung holds 2.5 s. Then he is flat and limp for a time. |

Spread wins over Brace, and Brace wins over Ball. A key that is down in the
pull holds through the launch. In a ball a folded limb passes its hit to the
part behind it: an arm to his torso, a leg to his pelvis. So a ball has no
weak limb.

### The pop (the ball's bounce)

The pop needs no release. While the A key is down and the ball is deep
enough (half of the full curl), each hit on a surface ends in a pop. The pop
comes at the end of the stop of his body on the surface: the first tick in
which the push of the surface is less than half of the largest push of that
hit. Then, for 0.10 s, each part of him snaps back to its place in his own
shape and his body is 2.4 times as stiff.

The energy of the pop has two sources, and both are real squash:

1. A squash puts work into the hold of his shape. The hold keeps 85 % of it
   in a store, and the pop gives the store back.
2. In the pop his muscles load the spring again: the spring energy of the
   way of each part back to its place, at the deepest point, 250 J at most.

One hit gives one pop. The next pop needs a new hit, 0.12 s or more after the
one before. A key that goes down in the stop still gives the pop: the key
has no moment to hit. No timer on the contact adds speed, and no rule adds a
number to his speed. The same keys at the same ticks give the same result.

### The brace (the smash)

A braced body does not come back off a surface: he keeps 0.2 of the speed
that a soft body keeps. His hit on a goal counts `BRACE_SMASH` times (2.0).
The force of a hit and the hurt of his head both grow with the square of his
speed, so the brace gives 2 times the force for about 2 times the hurt of
his head. The player pays for the smash with the helmet or with a shorter
pull.

### The same launch at one wall

Stage 4's wall, the sling, a full pull at 28 degrees, Gummy, the best gear
(helmet 3, kneepads 3, chestpad 3). The wall holds, so the tool reads the
whole hit (`tests/server/range_acts_proof.py --part wall`). The share is the
part of the head's limit that the hit used.

| Pose | Speed in | Force on the wall | Speed back | Head's share |
|---|---|---|---|---|
| No key | 18.9 m/s | 3712 N | 2.6 m/s | 0.47 |
| Spread | 15.9 m/s | 3121 N | 2.4 m/s | 0.44 |
| Ball | 19.0 m/s | 4300 N | 5.9 m/s (3 pops) | 0.42 |
| Brace | 18.8 m/s | 8946 N | 0.6 m/s | 0.93 |

With the helmet below it (helmet 2) the same brace is a knock-out of his
head (1.26 of the limit).

### The poses are unlocks

The four poses are rows of the kit (`server/range_progress.py`, kind
"pose"). Each is one buy, and they come one at a time.

| Pose | Price | For sale | The stage that teaches it |
|---|---|---|---|
| Spread | $8 | From the start. It is the first buy of a new player, after one or two runs. | Updraft |
| Ball | $50 | After the clear of the Updraft. | Wall Kick |
| Brace | $120 | After the clear of the Wall Kick. | Gong |
| Balloon | $240 | After the clear of the Gong. | Float |

The buy of a pose opens its stage, and the card offers that stage. The
clear of the stage puts the next pose in the Shop, and the card says so. On
the Range a key does nothing for a pose that he does not own, and its chip
does not show. Wings (the Glide Suit) are for sale after the Spread: they
act in a spread only.

A stage that teaches lends its kit (the Sling, the Dome Helmet, the Piston
Guards, the Shell Armor), so the lesson is the pose and not the gear. It
pays a small prize.

### The stages of the poses

The measures are from `tests/server/range_pops_proof.py` (Gummy, the sling,
9 to 24 launches for each stage, the compiled core). A player of the proof
holds keys. No player lets a key go at a moment.

| Stage | It teaches | The goal | No key | The pose held | Other ways |
|---|---|---|---|---|---|
| Updraft | The Spread: a fan lifts a flat body over a wall. | Glass behind the wall, 600 N | 0 of 24 | 17 of 24 | The balloon 10, the ball 5 |
| Wall Kick | The Ball: he bounces off the foam, back onto a drum. | Drum, 700 N | 0 of 9 | 5 of 9 | The balloon 2 |
| Gong | The Brace: his hit rings a gong that a soft body cannot ring. | Gong, 5200 N | 0 of 20 (4482 N at the most) | 8 of 20, and 7 knock-outs | None |
| Float | The Balloon: he floats over a long room to the far glass. | Glass, 450 N | 0 of 20 | 6 of 20 | The ball 2 |
| Back Door | The ball's kick turns him round a corner. It is an open stage (below). | Thick glass on the back of the divider, 900 N | 0 of 20 | 9 of 20 | The balloon 5 |
| High Pad | He aims the launch at a pad that hangs. The kick drops him. | Drum, 400 N | 0 of 20 | 7 of 20 | The spread 2 |

When the key goes down changes the flight:

- **Updraft:** Space from the launch clears 17 of 24 launches, Space at
  the edge of the fan 16, and Space held from the pull 14. A hard flat
  launch needs the key before the fan. A soft lob takes it to the middle of
  the fan. Space behind the fan clears none: there is no air
  to ride, and he hits the wall as a body with no key does. The failure
  shows the reason.
- **Ball stages and the Gong:** the key down at 80 % of the approach flight
  clears as often as the key down from the start, or more often (Wall Kick
  7, Gong 10, Back Door 9, High Pad 12). On the Gong a late brace hurts
  less: 2 knock-outs against 7.
- **Float:** the lung is the store. D from the launch clears 5 of 20, and D
  after the first wall clears 6.

No pose held for the whole flight is the answer to most stages: each one
clears a fair share (30 % or more of the launches) on half of the stages at
the most (`tests/server/test_range_pops.py`).

The Back Door and the High Pad use the player's own kit and open after stage
4. Their first clears pay $250 and $270: between stage 4 ($210) and stage 5
($330). The stages that teach pay $30, $60, $100 and $140. The model's
players buy each pose and clear each stage on their way, and each rule of
the shop holds (`tests/server/test_range_economy.py`).

The Steel Wall and the Kick Hop of the build before are gone. Both needed a
timed release.

### The open stages

The first stages are narrow: each teaches one thing. An open stage has more
than one flight path to its goal. The paths come from the poses, the toys,
the gear and the aim together. The goal text of an open stage names the goal
only. The three open stages are the Back Door, the Rampart and the Long Hall
(`server/range_flight.py`, the rows with `"open": True`).

- **Back Door.** The glass is on the back of the divider, so he must come
  back to it. The glass is thick (900 N): a soft float back is not enough.
- **Rampart.** A roof keeps each launch low, and a wall of 4.5 m stands in
  the yard. The glass is behind the wall. The stage has no fan of its own.
- **Long Hall.** A hall of 48 m with two kerbs on its floor and a low roof
  of 16 m over its middle. The glass is at the far end. A plain launch lands
  before the second kerb, and a high launch hits the roof. One way goes over
  the roof (a fan lifts him before it). The other ways go under it.

The Rampart and the Long Hall open after the Float and stage 4, for a player
who owns the Balloon. They use his own kit and take a build of 3 spots.
Their first clears pay $290 and $310.

Clears on the grid of each stage (20 or 24 launches, Gummy, the sling):

| Stage | No key, no toy | The ways of the proof | Each pose held, no toy |
|---|---|---|---|
| Back Door | 0 of 20 | The ball that braces after its bounce 11, a fan with the balloon pose 11, the ball 9, the ball that spreads after its bounce 7, the balloon pose 5, the rocket 4 | Ball 9, balloon 5, brace 1, spread 0 |
| Rampart | 0 of 24 | The balloons 6, a fan with the balloon pose 5, a spring 4, the rocket 4, a fan with the spread 2 | Each pose 0 |
| Long Hall | 0 of 24 | A fan with the spread 10, the balloons with the rocket 6, a fan with the balloons 4, the rocket 3, the balloon pose 2, the balloons 2 | Balloon 1, the others 0 |

On each open stage the best way clears more launches than each pose that
the player holds for the whole flight. Input in the flight counts:

- **Back Door:** the ball that braces after its bounce clears 11 launches.
  The ball that stays a ball clears 9, and the ball that spreads after its
  bounce clears 7. None of these runs ends hurt. The brace is the answer to
  the thick glass.
- **Long Hall:** with the same fan, the spread that he lets go after the fan
  clears 10 launches. The spread that he holds to the end clears 6: it
  slows him.

The join of 2026-12-09 changed two stages. On the Back Door a fan with the
balloon pose cleared 19 of 20 launches with a glass of 550 N. The glass is
900 N now, and no way is far wider than the others. On the Long Hall the
proof has two more ways with no pose (the balloons with the rocket, and a
fan with the balloons). The widest way there is a fan with the spread, and
the next way is 6 against its 10.

A search adds the ways that nobody planned
(`python tests/server/range_pops_proof.py --search`,
`tests/server/range_open_search.json`). It flies 300 simple random setups
on each stage: a launch, zero to two poses with random times, and a random
build. Then it makes each clear small: a tool goes when the flight clears
without it. The tools that stay are the kind of the clear.

| Stage | Clears of 300 | Kinds | Kinds that are not planned |
|---|---|---|---|
| Back Door | 7 | 3 | 1: the balloon pose with the spread |
| Rampart | 15 | 8 | 5, for example the balloons with a fan (6 clears), and a spring with the balloon pose |
| Long Hall | 5 | 5 | 4, for example a spring alone, and a mattress with the rocket |

The Back Door fails one rule of this part: the search must find 4 kinds, and
2 kinds that are not planned. Its thick glass leaves 3 kinds and 1. The test
records the failure and the rule did not change. The cause is the trade of
the join: with a thin glass (550 N) one build cleared 19 of 20 launches, and
with the thick glass few random setups hit hard enough.

`tests/server/test_range_open.py` holds each rule of this part.

### Toys cost

Each stage has spots for its build, and each toy takes spots
(`server/toybox.py` `TOY_SPOTS`). A fan, a bounce pad, a mattress, a spring
and the balloons take 1 spot each. The rocket takes 2. A toy on Boop takes
spots as a toy on the course does. The tray shows the cost of each toy as
dots on its tile. A stage of the track has 2 or 3 spots, the Rampart and the
Long Hall have 3, and a stage that teaches one pose has none.

No toy alone is the answer to most stages. The measure: 40 random launches
with no key on each stage of this section that takes a build. The number is
the count of launches that the toy clears and the flight with no toy does
not clear.

| Stage | Fan | Pad | Mattress | Spring | Balloons | Rocket |
|---|---|---|---|---|---|---|
| Back Door | 0 | 0 | 0 | 0 | 0 | 8 |
| High Pad | 3 | 0 | 0 | 1 | 0 | 9 |
| Rampart | 2 | 0 | 0 | 4 | 1 | 2 |
| Long Hall | 0 | 0 | 0 | 1 | 4 | 0 |

A toy "answers" a stage when it adds a clear on 1 launch in 10 or more. The
rocket alone answers 2 of the 4 stages, the spring 1 and the balloons 1.
The rocket is the strongest toy alone, so it takes 2 spots.

### The Moves medals

The stages of the poses are a part of each player's way, and a run there
sets no record of distance or of force. A sixth goal ladder counts them:
1, 2, 4 and 6 of the 8 stages cleared give the four "moves" medals ($3, $8,
$20, $40). With it, no player of the model has more than 8 runs with no medal.

### The ball on each material

The tune of the ball stages is for Gummy. Measured on two other materials
(`range_pops_proof.py`, the sets of the windows file): Jelly clears the Wall
Kick as a ball in 5 of 9 launches, and with no key in 1. Dough clears the
Back Door as a ball in 5 of 20 and with no key in none: the ball's kick is
all the spring that Dough has. The other materials have no balance yet.

Each count in this section is the measure of 2026-12-09. The home of the
measure is `tests/server/range_pops_windows.json`, and
`python tests/server/range_pops_proof.py --windows` writes it again.

### What the player sees on his body

The player reads the pose on Boop, with no text over the play space
(`client/src/act_fx.js`).

- A ball that is deep enough for a pop gives his skin a warm glow. A squash
  makes the glow stronger: it shows the store.
- The pop itself is one pale flash and one short sound. Its strength is the
  energy that the pop gave back.
- A brace has no glow. A braced Boop shows the stiff red look.
- One press of a key makes one soft tick. A held key makes no more sound.

The Far Field's ball uses the same glow, flash and sound.

### The play room

The room has each pose from the start and pays nothing. While the Hand
holds Boop, A makes him a ball and S braces him. The key holds the act after
the throw. With no Boop in the Hand these keys keep their own jobs (A: the
soften ray, S: the settings). A held key keeps the pose through the stun of
a hit.

Measured in the room with Body 2, Gummy (2026-12-09):

| Pose | A drop on the floor at 5 m/s: speed back up | A throw at the wall at 12 m/s: speed back |
|---|---|---|
| No key | 1.6 m/s | 3.6 m/s |
| Ball | 5.1 m/s | 4.2 m/s |
| Brace | 1.0 m/s | 0.3 to 0.6 m/s |

The ball's pop is a kick: it can send him higher than he fell from.

## 13. Body 2 on the Range: the air in flight (2026-12-09)

Boop's body on the Range is Body 2 (`server/body2.py`): the clusters of
before with a closed skin and a breath. It is the body of the room too, so
the player meets one Boop in both places. Body 1 stays behind the switch
(`set_body2` off) for one more build. The launch table
(`server/range_launch_load.json`) and the zones of the gauge are measured
on Body 2. The measures of section 12 were made on Body 1.

The air key works in flight, on each stage and on the Far Field: hold D to
puff him up, release D to blow the air out. At the launcher D pans the view.
A chip "D Puff" shows the key in flight. The limit is his lung: a full puff
for 2.5 s, then he blows the air out himself. Each new body at the launcher
has a full lung and his own size.

- Balloon: a lift of 0.7 g at the full puff, and the Range's own air on his
  bigger skin. He floats: a drop from 12 m at 15 m/s stays in the air 1.5
  times as long. He bounces: on turf his rebound is 8 times as high.
- Pancake: flat for 0.7 s, down to 0.06 m high at the flattest (his own
  height is 0.39 m). He slides (0.1 of his grip) and slides under a low gap.
  On the Far Field's pond a pancake skims as a spread body does.
- A blow-out is no hit: no crush and no stars.

What a stage can build on with the air is in `docs/worklog/boop-acts.md`
("Air in flight"). The measures are in `docs/worklog/opus-body-2.md`.

## 14. The flight you steer (2026-12-10)

The owner's words: a glide and a booster are fun, a tight timing window is
not. Input is a core part of the flight, and the skill is the choice. The
code is `server/range_pilot.py`, `server/range_flight.py` (the wing) and
`server/toybox.py` (the rocket). The wire is `docs/PROTOCOL.md` §10.11.

### The keys

- **Space**: spread (as before).
- **Up and Down** (the arrow keys): tip his nose while he is spread. Each
  arrow key also spreads him, so one key does both. Up trades speed for
  height. Down trades height for speed. The key is held, and its effect
  grows while it is down: there is no moment to hit.
- **F or Right** (held): the rocket on his back burns. Release to stop. The
  fuel does not come back in the flight.
- **S stays the Brace.** The tip keys are the arrows, not W and S, so no key
  changes its job.

### The steered glide

- The lift and the drag come from his real spread shape and his speed.
  Up holds the angle of the most lift. Down lowers his nose to a dive.
- **The stall is real.** Up at low speed passes the stall angle: the lift
  falls, his nose drops and his arms flail. The Tip chip goes red. Let go
  of Up, or push Down, and he flies again. With no key there is no stall:
  the flight of before stays as it was.
- **A floppy body glides worse** (on the long courses). A flail of his limbs
  across the wing takes lift and adds drag. A lost limb takes its share of
  the wing and adds drag. Balloon and Spread together give a bigger wing.
  The short stages keep the wing of before: their hits are tuned to it.
- **The swept wing.** On the Far Field the wind pins his arms over 46 m/s of
  air speed. A tip key sweeps them half open at any speed, so Up can pull
  him out of a fast dive. With no key the old rule holds.
- The wing tiers of the shop now also differ in control (how hard a tip key
  turns him) and in the stall angle.

### The booster

- A kit row `booster` on the Far Field: Pocket Rocket ($150, 2 s of fuel),
  Twin Rocket ($400, 3.5 s), Comet Rocket ($600, 6 s), each with a harder
  push. A run straps it at the launch. The push goes along his body, so the
  tip keys aim it. It does not burn on the rail.
- **The fuel shows on the rocket**: four lamp rings go dark from the top. The
  last one blinks red when the fuel is low. The empty rocket stays on his
  back, dark. The Boost chip in the top band has a small tank that drains
  with it. Nothing is written over the play space.
- The toy rocket of a stage burns the same way: hold F.

### The first flight

The first flight after the Spread shows keycaps beside Boop, with no words:
[Space] over him, then [Up] over him and [Down] under him, and [F] behind
him when a rocket is on his back. Each cap goes when its key works, and it
does not come back (`client/src/flight_hints.js`).

### The ramp (measured on the compiled core, 2026-12-10)

No key against a fair player (burn nose up, sail in the wind, pull out of a
dive, flare at the ground). One to three flights for each kit:

| Kit | No key | Fair player |
|---|---|---|
| Cannon 1, no wings | 46 m | 163 m |
| + Pocket Rocket | 46 m | 515 m |
| + Hop Rail | 253 m (knock-out) | 3.2 km |
| + Paper Wings | 253 m (knock-out) | 4.5 km |
| + Twin Rocket | 253 m (knock-out) | 5.7 to 5.9 km |
| + Zip Rail, Stunt Glider | 1.2 km (knock-out) | 8.1 to 11 km |
| + Comet Rocket | 1.2 km (knock-out) | 8.2 km (one burn), 13.6 to 13.7 km (fuel saved) |
| Cannon 4, Comet Wing, Sky Rail, Comet Rocket | 2.6 km | 11.4 to 11.7 km (one burn), 14.1 to 14.4 km (fuel saved) |

**The fuel is a choice.** One long burn at the start climbs to 450 m. A
player who burns to about 300 m and keeps the rest for a climb low down
later goes much farther. Such flights reach the run's limit of 300 s. A
flight with one burn takes 1 to 2.5 minutes. The Far Field's pay is almost
flat past 700 m (§11), so a longer flight gives a best and medals, not much
more money.

### A new way on a stage

The Brick Viaduct asks him to dive under the cap. Before, the dive was the
release of Space at one place. Now Down steers the dive at the gap. With the
stage's kit (cannon, angle 24°): the release cleared 7 of 12 launches (pulls
0.75, 0.82 and 0.90, dives from 76, 84, 92 and 100 m). The steered dive
cleared 10 of 12, from each dive point up to 92 m.
