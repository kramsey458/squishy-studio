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
- Pay by distance, medals at 1 km, 2.5 km, 10 km and 25 km, and a record.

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
- **A catcher adds a fixed speed along its band.** A limp body gets 72 % of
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
  bounces) starts each new ride. Reason: thick air.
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
  time limit) and the top kit on the wind (300 s). The fixes are the five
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

- The Far Field on the web preview (Pyodide in the browser). The preview
  builds with `server/range_far.py`, and its solver path passes the tests
  with the native build of the same core. No flight was played on that page,
  and the cost of a tick there in a flight of minutes is not measured. The
  pictures come from the page with the local server.
- The pace of a ride on the wind. A flight of 2 to 4 minutes with one key
  held can be dull. The owner must feel it.
- The Sling with a rail (not measured: the model uses the cannon's rows).
- The landmarks at 25 km and beyond were not reached in a picture, and no
  measured flight reached the 25 km medal.
- The ground stains of the hurt look can move when the origin moves.
- The spark effects and the impact light are not moved to the true place
  past 1,100 m.
- His face has no look of its own for TENSE. The chip at the edge shows it.
- With a lost limb the stretch and the larger picture are off.
- A player can buy a rail before the last wall falls. The model's player
  does not, and I did not lock it.
- The timing of the page on a slow computer in the wide view.
