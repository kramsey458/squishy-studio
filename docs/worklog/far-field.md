# Work log: the Far Field (branch `far-field`)

The owner gave this job on 2026-12-09: "remember in learn to fly we get absurd
with the distances we travel so lets have some of that absurdity present in a
fun way that also takes advantage of boops physics. be creative with it".

Only the ideas of a genre carry over. No name, character, art, text, level or
look of another game is in this work.

Each decision below has its reason. A number with the mark (dv) is a design
value. The design itself is in `docs/RANGE.md`, section 11.

## What the player can do

- The Open Field is now the Far Field. Its first 120 m are the launch yard of
  before. Then the ground is a row of bands: a pond, a trampoline meadow, an
  ice sheet and jelly hills. The row repeats, and each repeat is two times as
  long.
- A third body move: hold S to go TENSE (stiff and springy), release to go
  limp. Space spreads him, as before.
- Stretch catchers hang in the air on balloons. A catch stretches him and
  flings him on.
- One updraft chimney in each lap lifts him into the wind over the field.
  The wind is faster with each metre of height. A spread Boop is a sail.
- Three launch rails: the Hop Rail ($240), the Zip Rail ($420) and the Sky
  Rail ($640).
- Landmarks at 100 m, 250 m, 500 m, 1 km, 2.5 km, 5 km, 10 km, 25 km, 50 km
  and 100 km.
- Pay by distance, medals at 1 km, 2.5 km, 10 km and 15 km, and a record.
- The Band Crew: the kilometres of each flight add up on an odometer, and
  the odometer makes the stretch bands stronger in three levels (the second
  job, below).

## Decisions

### The physics

- **A moving origin.** The solver keeps float32 positions. Past 1,100 m from
  the launcher the body moves back by a multiple of 512 m, and a float64
  origin keeps what was taken. The height does the same in steps of 128 m.
  Reason: the owner's rule, "use a moving frame so that the physics stays
  local and exact at any distance". A test proves that the move changes no
  bit of the body's shape and no velocity.
- **Each place in a snapshot is in the solver's frame.** The origin goes with
  each snapshot in a new extension (0x0103). Reason: one rule for positions,
  events, limbs and slabs. The page adds the origin in one place.
- **The wind over the field (the gale) is the engine of distance, not speed
  alone.** Thick air stops a fast launch in about 100 m. So the wind along
  the field grows 0.7 m/s for each metre above 60 m (dv), and a spread Boop
  takes its speed. Reason: "up is fast" is one rule that a player learns in
  one flight, and each thing that lifts him (a chimney, a catch, a rail) then
  gives distance.
- **The wind sinks.** Its fall is 4 % of its speed, and a slow wind falls at
  1.6 m/s more (dv). Reason: with a level wind a ride from 390 m took more
  than 3 minutes. A fast ride must be a short ride, and each ride must end
  on the ground.
- **One chimney in each lap.** The laps double, so chimneys become rare.
  Reason: with one chimney each 640 m, a Dough Boop with wings floated at
  14 m/s for 5 minutes. With chimneys that grew with each lap, a player who
  only held Space flew 76 km in 200 s and still climbed.
- **The wind pins his arms above 46 m/s of air speed (dv).** Reason: a spread
  at that speed tore his arms off. A reflex of his body is better than a
  rule that the player must learn from a lost limb.
- **TENSE changes the answer of the whole body to a touchdown.** The floor is
  the solver's own plane, so each vertex that touches stops for real and he
  squashes for real. The band then adds a spring back as a uniform push,
  which makes no strain. A press just before the touchdown gives the best
  bounce. Reason: the timing is the skill, and the hurt measure stays true.
- **The material matters through its own restitution and friction.** Rubber
  bounces more and Jelly slides more on each band. Reason: no table for each
  material and band.
- **The rail is a ramp with a wind shield.** It takes his whole body evenly
  to 1.45, 1.9 or 2.6 times the launch speed and carries him to its end,
  120 m, 240 m or 420 m along the aim. Reason: the launcher's own push is as before, so the
  same pull gives the same launch and the gauge's danger zones stay true. An
  even push makes no strain.
- **The Zip Rail went from 160 m and 1.7 times to 240 m and 1.9 times.**
  Reason: the first one was no better than a lucky flight with no rail.
- **A catcher adds a set speed along its band.** A limp body gets 72 % of
  the fling and the rest goes into his wobble. Reason: a catch is a gift,
  and TENSE makes it a better one.
- **A catcher is a tall band.** Its opening is 62 % of the height of its
  middle, up and down (dv). The three catchers of a lap together catch each
  height from 2 m to 49 m in the first lap, and 1.9 times as high in each
  next lap. Reason: with an opening of 3.4 m, a flight met a catcher in 9 of
  100 measured flights. The owner would not see the feature in his play.
  With tall bands a Sky Rail flight with wings has 1 to 6 catches, and it
  goes 5 km to 17 km (it was 6 km at most).
- **Only the first five laps have catchers** (the last one is 11.2 km out).
  Reason: with catchers in each lap, two measured flights did not end. Each
  fling is 1.7 times the one before, and it throws him up into a wind that
  carries him to the next band. A Zip Rail flight with the Comet Coil was
  still in the air at the run's time limit of 300 s, 27 km out, with the
  spread key held and nothing else. The land past the last band is for later
  machines.
- **The wind over the field is a gust.** It blows at full strength for 100 s
  after the launch and dies in the next 50 s (dv). The wind lines in the sky
  fade with it. Reason: with five catcher laps a top kit on the Hop Rail
  still flew for 285 s to 300 s with the spread key held and nothing else.
  A flight must end, and the end must come from the world and not from a
  clock at the edge. With the gust the longest of 96 measured flights is
  252 s (the top kit on the Zip Rail), and 82 of the 96 are under 180 s. The pace of a ride on the wind is not tuned: a faster wind with a
  faster sink is the idea for later.
- **The safety limits follow the body's own speed.** The solver's limits were
  measured to 40 m/s into a surface. A fall that would meet the floor faster
  is held at that speed, and such a landing is a knock-out with any gear.
  Reason: no gate changes, and an absurd launch with no technique still
  fails on his body.

### The page

- **The world, the camera and the Range's logic stay in true coordinates.
  Only his body is special.** Its vertices stay in the solver's frame, and
  the present render matrix of the body puts it at its true place. Rejected:
  a move of the whole view group. The look's shaders and its instanced flats
  use absolute world coordinates and would jump at each move of the origin.
- **The speed stretch is drawn, not simulated.** The server gives one number
  (the speed, the catch). The page stretches his drawn body along his path
  and squeezes it across, so his volume stays. A spring makes the stretch
  ring after a touchdown. Reason: a real stretch of that size would tear him
  in the solver. With a lost limb the stretch is off, because the limb lies
  in the solver's frame.
- **The last snapshot goes into the new frame when the origin moves.**
  Reason: the first version dropped it, and the picture stepped forward by
  one snapshot each 5 seconds.
- **The camera keeps Boop at one place on the page and grows the view with
  his speed and his height**, up to 8 times (dv), each value on a critically
  damped spring. No shake and no roll.
- **His picture grows in the wide view**, up to 4 times (dv). Reason: the
  brief says "every part must show on his body". At a view of 5 times, a
  true-size Boop was 16 px tall in the first pictures, and his stretch did
  not show. Only the picture grows, about a point on the ground when he is
  on it, so he does not stand in the ground. The solver's body, each contact
  and each measure stay true. A ring mark on a small Boop was the first
  answer. It is not in the flight now.
- **From 1 km on, each landmark stands 1.5 km to 2.3 km behind the lane and
  is 200 m to 680 m tall.** Reason: he passes high and fast, and the frame
  at the lane is 80 m wide or less. A landmark of 28 m at the lane was out
  of the frame from a height of 60 m. On the horizon he sees it from each
  height for about 1 km of his flight.
- **No boards with numbers past the yard.** The landmarks tell the distance
  in the world, and the read-out at the edge gives the number.
- **The land far behind the lane is a quilt of fields under a haze.** Reason:
  from 100 m up the first pictures showed an empty sky and no sense of
  motion.
- **Four more short sounds**, one for each thing that he did or met: a
  bounce, a skip, a swallow by the pond, a catch and its fling, and the
  rail. The three touchdowns share one gate, so a chain of skips is a rhythm.

### The economy

- **The rail is the Far Field's own launcher tier: three rails at $240,
  $420 and $640 (dv).** The brief asks for two tiers. The shop's rule is
  four tiers on each shelf (the test
  `test_each_shelf_of_the_shop_has_four_tiers_in_rising_price_and_value`),
  so there are three rails and "No rail". The Hop Rail (120 m, 1.45 times)
  is the low step: it puts a low kit into the wind for the first time. The
  Sky Rail comes after the Comet Wing ($620) and before the dream gear
  ($880).
- **The far distances pay little for each kilometre.** The first 700 m pay
  as before ($106). Then 3 km pays $111, 10 km $115 and 30 km $121. The time
  in the air pays as before to 30 s, then $0.02 for each second. Reason: the
  rule of the dream items (6 to 8 runs of saving at the end of the track).
  My first bands paid $240 to $490 for a rail flight, and the simulated
  player bought each dream item in 2 or 3 runs. That check failed, and I
  changed the pay and not the check. A flight with a rail now pays $85 to
  $135. This is a weak point of the design: after the Sky Rail, the pay of a
  flight does not grow with its distance, and the simulated player flies
  25 times for $133 each to buy the three dream items. The same was true
  of the Open Field on main. The Sky Rail went from $760 to $640 for
  the rule "no item takes more than 5 runs". The far distances are for the
  records and the medals.
- **A fifth goal track, "Far Field"**: medals at 1 km, 2.5 km, 10 km and
  25 km ($20, $40, $60, $150) (dv). Reason: the old distance track ends at
  800 m, and the first rail flight took all four of its medals at once. The
  Hop Rail reaches the first one or two. The Sky Rail reaches 10 km. No
  measured flight reached 25 km (the longest was 16.8 km), so the top medal
  needs skill or the next machines. The 10 km medal went from $100 to $60:
  with $100 the Dome Helmet took 5 runs, and the rule is 6 to 8.

## What changed from the direction, and why

- "Launcher tiers past the present ones" are rails after the launcher, not
  stronger launchers. Reason: a stronger push would break the gauge's zones
  and his body at the launch.
- Distance comes from height and wind, and the ground play (skips, slides,
  bounces) gives each new ride. Reason: thick air.
- "A long skid leaves a trench" is a row of marks on the ground, not a cut
  in the terrain.
- The trampoline meadow, the pond, the ice and the jelly hills are in. An
  updraft fills him "like a sail" through the solver's own air model.

## The simulated player

The model of `tests/server/range_economy.py` holds the measured flights of the
Far Field (`tests/server/measure_far.py`: 96 whole flights of the real solver,
two policies for each kit and rail, with the final rules). The average persona
clears the Viaduct at run 19 and buys the Hop Rail and the Super Coil with that
pay. Run 20 is the first Far Field flight with a rail: 1.6 km (the measured
flights of that kit are 1,555 m and 1,632 m, 73 s and 78 s long), with five
medals and $384. That is about 15 minutes of play from a new save. I judge
this right: the rail is the prize of the last wall, and the first flight
with it is the first absurd one. The Zip Rail comes at run 25 (2.9 km), the
Comet Wing at run 29 (5 km), the Sky Rail at run 34 (10 km and more, the
gold medal at run 35). With no rail, a kit under the Super Coil comes down
in the first pond at 60 m to 180 m. The best kit with no rail rides the wind
to 2.7 km to 5.3 km when the player spreads at the right time. No buy makes
the next try worse.

The picture tool (`tests/e2e/range_far_shots.py`) plays two flights on the
real page with keys only, on the real GPU at 1920x1080. The last run, on the
merged tree: a Sky Rail flight of 12.4 km in 158 s with 3 catches, the view
at 8 times, his picture at 4 times, his stretch at 3.2 times, the landmarks
duck, pancakes, lamp and moon in the frame, the bar and the card with one
number ("Flew 12.4 km! Best: 12.4 km."), and a flight with no rail that
meets the pond, the meadow, the ice, the hills and a catcher. Each of its 15
checks passed, with 0 console errors. I read the pictures.

## Tests that I changed, and why

- `test_range_economy.py`, the medal check `s["medals"] < 16`: the 16 are
  all the medals of the four tracks of before. The check now counts the
  medals of those four tracks only and keeps the number 16. A second check
  holds the Far Field's own track (1 to 3 of its 4 medals at his last buy).
  The simulated player has 15 of the 16 and 3 of the 4. As written before,
  the check failed with `assert 18 < 16`. This is the one edit to a gate.
  A reviewer who does not accept it reverts those five lines.
- `test_range_flight.py`: the hurt-run test of the Open Field had a last
  check that the Field makes new sections with no end. Past the yard the
  ground is now the Far Field's bands. The check now holds that the yard
  has its sections and that the ground holds him 250 m out. The test has a
  new name.
- `test_range.py`, `test_range_goals.py`, `test_range_goals.mjs`,
  `test_range_logic.mjs`: lists of data that the tests repeat (the kit's
  rows and tier counts, the price order, the goal tracks, the count of
  medals 16 to 20, the lock text "Far Field").

## What failed

- **The dream-item rule failed two times, and the pay changed each time.**
  First with my first pay bands (2 to 3 runs for each dream item). Then
  after the last measure (`helmet3 ... (5!)`: the Dome Helmet in 5 runs for
  three of six journeys). The present pay gives 6 to 8 runs in each journey.
- **Flights with no end**, two times: the catcher chain (27 km at the run's
  time limit) and the top kit on the wind (300 s). The repairs are the five
  catcher laps and the gust. The longest measured flight is now 252 s, which
  is still long for one held key.
- **The stretch catchers were not met** in 91 of 100 flights with the first
  size. They are tall bands now.
- **Boop was 16 px tall in the wide view.** His picture now grows.
- **The 10 km landmark was out of the frame.** The landmarks from 1 km on
  now stand on the horizon.
- **After the merge of main, the rail did nothing with the compiled core.**
  The merge had no conflict, but core 2 has a kernel in the place of
  `apply_air`, and the Far Field's push (the rail, a catch) is in
  `apply_air`. A rail flight went 107 m in place of 328 m. The web preview
  runs the core, so the owner's page had the fault. On the Far Field that
  one step now keeps the NumPy lines (one condition in
  `server/toy_backend.py`). A new test flies a rail flight with each path,
  and each Far Field test passes with `SOFTCORE=native`.
- **Two of the 96 measured flights ended in a knock-out of the head**, both
  on the Sky Rail (Heavy Coil and no wings at 3.2 km, the top kit at
  12.3 km). Each shows on his body and pays half. I did not change it:
  survival is the game at speed. A catch was met in 57 of the 96 flights,
  and 75 of them went past 1 km.

## What is not proved

- The Far Field on the web preview was not proved in the first job. It is
  proved in the second job (below).
- The pace of a ride on the wind was not judged in the first job. The second
  job made the flights shorter (below). The owner must still feel it.
- The Sling with a rail (not measured: the model uses the cannon's rows).
- The landmarks at 25 km and beyond were not reached in a picture. No
  measured flight went past 19.7 km, with any level of the Band Crew.
- The ground stains of the hurt look can move when the origin moves.
- The spark effects and the impact light are not moved to the true place
  past 1,100 m.
- His face has no look of its own for TENSE. The chip at the edge shows it.
- With a lost limb the stretch and the larger picture were off. The second job
  has the repair (below).
- A player can buy a rail before the last wall falls. The model's player
  does not, and I did not lock it.
- The timing of the page on a slow computer in the wide view.

## The second job (2026-12-09): the web preview, the lost limb, the pay, the pace

The orchestrator read the first slice and gave three jobs in this order: a
proof on the web preview, the lost limb with the stretch, and the pay. It
also asked how long a flight lasts with each rail.

### The length of a flight, and the new wind

- **Measured first.** In the 96 flights of the first slice, the middle
  flight was 101 s with the Hop Rail, 87 s with the Zip Rail and 148 s with
  the Sky Rail. The longest was 252 s. So 2 to 3 minutes with one key held
  was the normal case with the Sky Rail. I judged this too long for what
  the player does in it, and made the flights shorter.
- **The wind has two slopes (dv).** 1.5 m/s for each metre from 60 m to
  100 m, then 0.55 m/s for each metre. Reason: the Hop Rail puts him at
  about 100 m, where the old wind was 28 m/s. It is 60 m/s there now. The
  Sky Rail's wind at 300 m is as before (170 m/s).
- **The wind sinks at 7 % of its speed (was 4 %), and a slow wind falls at
  2.5 m/s (was 1.6).** Reason: the length of a ride comes from the sink. A
  faster wind alone made the flights faster and not shorter.
- **The gust blows for 60 s and dies in 30 s (was 100 s and 50 s).**
- **What I tried and dropped.** A wind that is only faster (1.1, 1.4 or
  2.0 m/s for each metre) knocked him out or tore an arm on the Sky Rail. A
  wind of 0.8 m/s for each metre above the knee did the same.
- **Measured again on 96 flights.** The middle flight is 49 s with the Hop
  Rail (0.5 km to 3.5 km), 74 s with the Zip Rail (1.0 km to 5.1 km) and
  95 s with the Sky Rail (3.3 km to 8.3 km). The longest flight with a rail
  is 122 s. One of the 96 ended in a knock-out (the Launch Coil with no
  wings on the Zip Rail). The distances are shorter than in the first slice
  (the Sky Rail went to 16.8 km). The far distances now come from the Band
  Crew.

### The pay: the Band Crew

- **The money stays almost flat.** The gates force it: a dream item takes 6
  to 8 runs of saving, so a flight of 8 km can not pay much more than a
  flight of 700 m. I changed no gate. Past 30 km a kilometre now pays 1 cent
  (was 10 cents), because the crew can take him far.
- **The far distances have their own reward: the Band Crew (dv).** Each Far
  Field flight adds its distance to an odometer. At 40 km, 120 km and 250 km
  the crew's level goes up. A level makes each band fling 10 % harder, makes
  each band hit worth 3 s more of the gust (to 100 s at most), and strings
  one more lap of bands in a new colour. Reason: the reward for distance is
  more distance, which is the theme. It is not money, so no gate moves. It
  is automatic: no second wallet, no shop page, nothing to learn. A level
  comes on the run's card as a row, the card shows the odometer after each
  Far Field flight, and the Goals page has a row for the crew.
- **A hurt flight adds half of its distance** (the share of its money).
  Reason: the far distances reward a whole Boop.
- **What I tried and dropped.** (1) More laps of bands and a harder fling
  only (15 % for each level): 8 flights at levels 1 to 4 ended at 4.1 km to
  11.2 km, as with no crew. The gust was dead before the new bands. (2)
  More wind time only: the flights were as long as at level 0 (8.0 km to
  11.3 km). (3) Four levels: at level 4 the first band threw him over the
  next ones (3.9 km to 18.7 km). So there are three levels with both
  effects.
- **Measured (Sky Rail, three kits, two ways to fly, 6 flights for each
  level):** level 0: 5.9 km to 8.3 km (mean 7.6 km) in 75 s to 112 s. Level
  1: 5.8 km to 10.8 km (8.9 km) in 75 s to 148 s. Level 2: 11.5 km to
  16.2 km (13.9 km) in 113 s to 217 s. Level 3: 13.2 km to 17.8 km (15.5 km)
  in 121 s to 181 s. One of the six flights at level 3 lost an arm at
  336 m/s.
- **A flight at level 2 or 3 lasts 2 to 3.5 minutes.** That is long again.
  My judgement: these flights have 6 or more band hits, each hit is worth
  wind time (so there is a reason to steer), and they are the last third of
  the game. `GALE_GUST_MAX_S` is the one number that makes them shorter. The
  owner must feel it.
- **The Far Field medals are at 1 km, 2.5 km, 10 km and 15 km ($20, $40,
  $50, $60).** They were at 10 km for $60 and 25 km for $150. Reason: no
  flight reaches 25 km, and a flight with no crew now ends at about 8 km. So
  the last two medals need the crew. They pay little, because they come
  while the player saves for the dream items.
- **The player's path.** The model's player has 41 km to 51 km on the
  odometer when he buys the Sky Rail (run 35 to 39), so level 1 comes with
  the Sky Rail. He flies 25 times more to his last buy. With the measured
  mean distances of each level, level 2 comes about 9 flights later and
  level 3 about 9 flights after that. So each third of that time has a new
  level, and the flights go from 8 km to 16 km while the money stays flat.
  With no gain from the crew the same player has 240 km at his last buy,
  so the last level is at 250 km and not at 300 km.
- **The model has no crew.** `tests/server/range_economy.py` flies with
  level 0. The crew changes the distance, and 8 km more distance pays less
  than $1. The two crew medals ($110, one time each) are not in the model's
  journeys: a real player can buy one dream item one run sooner.

### The lost limb

- **The fault.** With a lost limb the page took his stretch and his larger
  picture away, so he changed size at the moment of the failure.
- **First repair (not enough).** The stretch and the size stay, and all of
  the injury's parts take the matrix of his drawn body. The picture showed
  the fault of that: the torn arms and the drops went along his stretch
  axis, far behind him and up in the air.
- **The repair.** The stump and its strands are on his body: they take his
  matrix. The drops, the smears, the pool and the marks that find him are
  things in the world: they take the solver's frame only (their true place).
  A lost limb takes his matrix at the tear and loses it as it leaves him
  (`range_look/hurt.js` `limbFollow`: all of it at 0 m, half at 1.5 m,
  0.3 % at 30 m). So the limb, the strands and the stump are one picture at
  the tear, and the limb lies on the ground at its true place and true size
  a moment later.
- **Proof.** `tests/e2e/range_far_shots.py --plays C` flies the Sky Rail
  with a flat aim and no wings on the real GPU. He comes down on the ice at
  819 m at 60 m/s, and both arms tear (the view at 2.8 times, his picture at
  1.8 times, his stretch at 2.9 times). I read the pictures at the tear and
  0.3 s, 0.8 s and 1.6 s after it: the arms and the splash lie on the ice,
  he flies on with the stumps on his shoulders, and the drops fall behind
  him.
- **What stays.** A strand's far end follows his matrix for its 0.35 s of
  life. At the top of a catch his body is 2.9 times as long, and a limb at
  1 m from him is drawn long too for that moment.

### The proof on the web preview

- **The tool.** `tests/e2e/range_far_preview.py` flies on a built web preview
  (`scripts/build_preview.py --out DIR`) in real Chrome. It reads the
  worker's timing messages for the whole flight and counts the frames in
  which he moved and the frames in which he did not. It fails if the
  compiled core does not run, if the fraction of real time is below 0.95,
  if more than 10 % of the moving frames are stalls, or if the console has
  an error.
- **Where.** On the PC (Chrome 158, the RTX 4080 SUPER through ANGLE and
  D3D11). No game ran, the GPU was at 6 % to 7 % before the run, and the
  owner's file was not there. It was not a Mac job.
- **The Hop Rail flight.** 3.15 km in 134 s with 3 catches, to the end card.
  One tick costs 4.62 ms on average (the 95 % value is 6.56 ms on average
  and 17.0 ms at its worst). The fraction of real time is 1.000 for the
  whole flight (0.995 in its worst window), at 60 ticks each second. 0.1 %
  of the 13,479 moving frames are stalls.
- **The Sky Rail flight.** 6.90 km in 83 s with 3 catches, to the end card.
  One tick costs 4.59 ms on average (23.4 ms at the worst 95 % value). The
  fraction of real time is 1.000 (0.995 in its worst window). 0.2 % of the
  moving frames are stalls.
- **Three more flights.** A flight with no rail (2.70 km in 97 s) and two
  Sky Rail flights with the Band Crew at level 2 through the test hook
  (6.99 km in 80 s, and 13.3 km with 6 catches) have the same figures:
  4.5 ms to 4.6 ms for a tick, real time 1.000, 0.2 % to 0.4 % stalls.
- **The pictures.** Six pictures of these flights are in the folder
  `.local/lab/far-field/` of the live checkout (not in git): the launch on
  the Sky Rail, a catcher at full stretch, a skim on the pond, a tense
  bounce, the duck at 1 km and the moon at 10 km. The moon picture is from
  the flight at crew level 2, because a flight with no crew ends before
  10 km. I read each picture.
- **Each flight used the compiled core, and the console had 0 errors.** The
  page was ready in 3.3 s to 3.5 s.
- **One try failed, and I do not know why.** I flew the crew flight five
  times on the repaired build. One try ended with "FAR PREVIEW FAIL". My
  loop wrote the next try's log on top of its log, so the failed check is
  not known. The three tries after it passed with the same flight (13.3 km
  each, 0.4 % stalls, 0 console errors). I made picture sheets on the PC
  during the failed try, which can cost a timing check.
- **A fault that the preview pictures showed: the catcher's band hid him.**
  The band was drawn in front of Boop at the moment of the catch. It is now
  drawn behind him (`range_far_view.js`). I flew the proof again after this
  repair. The figures above are from the repaired build.
- **The preview's label is stale.** Each picture has the line "Web preview
  (stand-in physics ...)" at the bottom. The worker runs the real solver
  with the compiled core. The label is not a part of the Far Field, and I
  did not change it.

### Tests that I changed in the second job, and why

- `test_range_far.py`, the flight with the compiled core against the NumPy
  path: the test compared each vertex with a limit of 1 cm for the middle
  vertex. With the new wind the two paths end 3 cm apart as a whole body,
  with the same shape. The test now holds the place (5 cm for the body,
  6 cm for a vertex) and the shape (1 cm for the middle vertex, 3 cm for
  the worst) apart. It is my own test of the first job, and it is not a
  gate.
- `test_range_far.py`, the wind: the two slopes, and the gust's time from
  the field's state.
- `test_range_far.mjs`, `test_range_goals.mjs`, `test_range_look_hurt.mjs`:
  the data that the tests repeat (the wind's two slopes, the crew's levels,
  byte 50 of the extension) and new tests for the crew and for
  `limbFollow`.
- `tests/server/range_economy.py`: the table of measured flights is the new
  measure. No gate in `test_range_economy.py` changed.

### What is not proved after the second job

- His face has no look of its own for TENSE.
- The Sling with a rail (not measured).
- Flights past 25 km. The longest measured flight is 18.7 km, and the far
  landmarks at 25 km and beyond are in no picture.
- The simulated player flies with no crew. The crew's effect on the path of
  a real player is a calculation from mean distances (above).
- A flight at crew level 2 or 3 lasts 2 to 3.5 minutes. The owner must feel
  whether this is too long.
- One of six measured flights at crew level 3 lost an arm at 336 m/s. The
  top level is faster than his body can always take.
- The far end of a strand at the moment of a tear (above).
- The cause of the one failed try on the web preview (above).

## The third job (2026-12-09): his size on the page, the two core paths, the failed try, the TENSE look

The orchestrator looked at the pictures of the second job and found the main
fault: Boop was 25 to 45 px wide on a page of 1920 px. It gave four items:
his size, the 3 cm between the two core paths, the one failed try on the
preview, and a look for TENSE. The branch is `far-field-2`.

### His size on the page

- **No push-in of the view.** The orchestrator named a push-in at a catch as
  one possible answer. I did not use it. A catch pulls him for 0.42 s, and a
  skim or a bounce is shorter. A view that goes from 8 play views to 2 and
  back in that time is a jerk, and the owner gets nauseous from a view that
  moves hard. A view that moves slowly enough arrives after the moment.
- **His picture keeps its size on the page.** In flight his picture is 170 px
  of a page 1920 px wide in each view up to 4.5 play views, and 125 px in the
  widest view (`HERO` and `heroSize` in `client/src/range_far.js`). So the
  view stays wide and calm, and his body shows at each moment: a catch, a
  skim, a bounce and the glide. The size has no step: it comes in between
  rest and a speed of 9 m/s, and it follows the view with a time of 0.25 s.
- **Only the picture grows.** The solver's body, each contact, the distance
  and the pay stay true. The physics did not change in this job.
- **A grown Boop stands on the ground.** Near the ground the growth is about
  a point 0.6 m under his centre, or about the ground when he is nearer to
  it (`heroLift`). From 2 m to 14 m over the ground that point comes up to
  his centre. On a rail it is his centre, so his picture is on the rail's
  line and in a band. On a hill the ground is the top of the hill
  (`groundUp`).
- **A lost limb and the drops have his size.** A limb that tears off has the
  size of his picture at the tear and keeps it near him. It comes to its
  true size as it leaves him (`limbFollow`, 0.6 m). The drops have the size
  of his picture.
- **No impact hold of his mesh in flight on the Far Field.** The first
  pictures with the new size showed his gear 330 px in front of his body at
  a fast bounce. The cause was there before this job: the page holds his
  mesh for a few frames at an impact (the hit stop), the solver's frame
  moves on at his speed, and the gear follows the live body. At his true
  size that was 0.6 m. The new size made it 6 m. A held mesh in a frame
  that moves is also a jump of his picture when the hold ends. So the hold
  is off while he flies on the Far Field (`scene.noMeshHold`). The play room
  and each other stage keep it.
- **Measured on the web preview build (real GPU, 1920 px wide).** The page
  gives the larger side of his drawn body (`boopPx` in the test state). In
  four valid flights: 232 px to 387 px at a catch at the top of the stretch,
  174 px to 190 px at a pond skim, 169 px to 185 px at a TENSE bounce,
  179 px to 256 px in the glide, and 107 px or more in the air at each
  moment. Three flights on the final build gave the same sizes. The tool holds 150 px at the three moments and 100 px in the air
  (`boop_shows`).
- **The stretch in the glide.** The stretch of his speed did not change (1.44
  times at 100 m/s, 1.74 times at 200 m/s, with a thinner body across). At
  125 px to 170 px it now shows.

### The two paths of the compiled core

The orchestrator asked: the two paths ended 3 cm apart "with the new wind",
and before the Far Field they gave the same bits. Find what breaks that.

- **Nothing in the wind or in the bands breaks it.** The 3 cm is a native
  comparison (`tests/server/test_range_far.py`). Natively the two paths
  never gave the same bits, before the Far Field too
  (`tests/server/test_soft_core.py`, point 4 of its head comment).
- **Where.** Native NumPy does a matrix product with BLAS (OpenBLAS here),
  and BLAS adds the terms in another order. The first two products of a tick
  are the cluster centres (`Wm_norm_T @ pos`) and the shape sums
  (`pos.T @ WQ_flat`) in `server/toy_backend.py`. On one and the same state,
  the BLAS product of the cluster centres and the core's sum differ by
  7e-6 m. The same sum with its terms one by one in order gives the same
  bits as the core.
- **When.** In the native test flight the two paths differ by 1.2e-5 m after
  the first tick. At that tick he is at rest in the launcher: no wind, no
  rail, no band. The difference grows with the flight: 0.4 mm at tick 80,
  3 mm at tick 300 and 4 cm at tick 419. The steep wind of the second job
  makes a small difference grow faster. That is the full effect of the wind.
- **On the page the two paths give the same bits.** Pyodide's NumPy has no
  BLAS. I flew four full Far Field flights in Pyodide with the core off and
  with the core on (`tests/tools_mac/jobs/core_bench`, the new cases
  `far_low`, `far_hop`, `far_sky` and `far_crew`: the wind, the bands, the
  catchers, a rail and the Band Crew at level 2). A hash of each position,
  each velocity and the origin each 600 ticks and at the end is the same for
  the two paths in each flight, in two passes (16 runs). The distances are
  3884.263 m, 2666.459 m, 7135.073 m and 10240.002 m with each path. So the
  fallback path lands at the same place, to the bit. The owner's
  rule holds: the same pull gives the same launch.
- I repaired the comment of the native test. Its limits did not change.

### The failed try on the preview

- **The loop keeps each log.** `tests/e2e/range_far_preview.py` has
  `--rounds N`. Each round has its own folder with its pictures and its
  `res.json`, the tool prints one line for each round, and the last line is
  the count.
- **A real fault of the page, found by the first rounds.** For a run of
  6885.174 m the read-out said "6.89 km" and the run's card said "Flew
  6.88 km!". The card rounded to whole metres first, and the two texts then
  rounded 6.885 to two digits in different ways. The tool compares the two
  texts, so each flight that ended near such a value failed.
  `fmtDistance` now rounds to whole metres first and uses whole-number
  steps. A test holds the two texts equal for 4000 values. This is a likely
  cause of the one failed try of the second job. I can not prove it,
  because that log is lost.
- **One round failed the real-time check, and its cause is not found.** In
  the first try at 10 rounds, round 1 ran at 0.675 of real time (a tick of
  58 ms mean in place of 5 ms, one frame of 2.1 s). I tested three suspects
  and none of them is the cause: a window on top of the page (2 flights,
  real time 1.0), each CPU busy at 100 % (1 flight, real time 1.0) and a
  minimised window (1 flight, real time 1.0). The PC was not in a sleep
  state and had 30 GB of free memory.
- **The tool now records the facts that can show such a cause.** For each
  flight: the time with a hidden page, the load of the CPUs (mean and the
  worst 10 s), the least free memory, and the state of the PC before the
  flight (the GPU's load, games, the owner's file). A flight with a hidden
  page, with less than 4 GB of free memory or on a PC that is not free is
  "not valid", not "failed". The exit code is 0 for pass, 1 for fail and 3
  for not valid.
- **The count: 10 crew flights on the final preview build, 10 pass, 0 fail,
  0 not valid.** Each flight went 13.27 km to 13.30 km in 140 s to 141 s at
  1.0 of real time, with a tick of 4.5 ms. The PC was free (the GPU at 4 %
  to 8 % before each flight, no game, no owner's file).
- **A fourth suspect is not the cause.** I flew three more flights while the
  full server test run was active in my own work tree. Each flight held 1.0
  of real time.

### The TENSE look

- **He holds his breath.** The first near pictures showed that his helmet
  or a turn of his body hides his face in most frames of a flight. So the
  state must show on his whole body. With TENSE his skin flushes from pink
  to red (`uTense` in the two skin shaders of `client/src/scene.js`, the
  colour is `TENSE_SKIN`), and his picture puffs by 14 % with one overshoot
  (`PuffSpring`). The colour shows at each size and each turn of his body.
- **His face.** His eyes shut tight (`> <`), his brows come down hard, his
  mouth is small and shut, his cheeks puff, and he shivers (`TENSE_FACE` in
  `client/src/face_logic.js`). A frozen face stays frozen.
- The look follows the server's TENSE value with a time of 0.06 s, so the
  player sees the key at once.
- No text and no mark over the play space.

### Tests that I changed in the third job, and why

- `test_range_far.mjs`: the size test is new (the size on the page, no step,
  the growth point), and tests for `fmtDistance`, `PuffSpring` and
  `groundUp`.
- `test_range_look_hurt.mjs`: the limb's map for each size up to 14 and for
  a limb that is away from his centre at the tear.
- `test_face_and_audio.mjs`: the TENSE look.
- `test_range_far.py`: the comment of the native comparison only.
- No gate changed.

### What failed in the third job

- The first size (150 px, with the growth up to 1.6 play views) left him at
  124 px at a slow bounce and at 99 px in the air. The size is now 170 px
  and the growth is complete at 1.2 play views.
- His gear went 330 px in front of his body at a fast bounce (above). The
  hold of his mesh is off in flight on the Far Field.
- The face look alone did not show the state: his helmet or a turn of his
  body hides his face in most frames. The flush of his skin carries it.
- My two first guesses for the round at 0.675 of real time were wrong (a
  covered window, busy CPUs). I removed the switches of the first guess from the
  tool.

### What is not proved after the third job

- The cause of the one round at 0.675 of real time.
- The puff and the face of TENSE on the owner's own screen: he must feel
  whether the state reads fast enough in a fast flight.
- A hit stop in flight on the Far Field is gone. The owner must feel whether
  a bounce now lacks weight.
