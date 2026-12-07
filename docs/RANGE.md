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
  one. A small drawer goes back to a cleared stage.
- No stars, no timers, no ads, no second currency. The one score is the
  count of launches for the whole track.
- After a knock-out or a limb pop, Boop tumbles for 1.2 s (dv). Then the run
  card shows three items: one line with the result or the cause, the pay
  with at most two one-click buys (the buy that answers the failure first),
  and "Again" or "Next". The next launch is ready in 2 s or less.
- The same launch gives the same result: `range_again` resets the air tick,
  the barrier accumulators and puts Boop in one exact rest pose.

## 4. The six stages

| # | Rig | Size (dv) | Layout | Goal | It teaches |
|---|---|---|---|---|---|
| 1 | Cardboard Door | 12 x 5.5 m | Sling. A cardboard door (1.2 kN) 2.3 m high at 8 m, under a concrete lintel (0.3 m thick, from 2.46 m up). A foam backstop at 12.6 m | Break the door, stay whole | Calibrate the pull (a full pull knocks him out at launch), and aim through the doorway |
| 2 | Skylight Drop | 18 x 8.5 m | Sling. A concrete divider 3 m high at 6 m. A glass roof (0.84 kN) 2.5 m high from 8 to 16 m. A concrete end wall | Lob over the divider, dive through the glass, survive the floor | The high lob. Spread to line up, tuck to dive, spread to land. It gives the Spring Cannon for free |
| 3 | Bullseye Bell | 18 x 5.5 m | Sling or cannon. A low steel beam at 9 m. A bell (0.5 kN) at 15.5 m. A concrete backstop | Pass under the beam, ring the bell, survive the stop | The choice of launcher, and the upper limit |
| 4 | Brick Wall | 20 x 6 m | A brick barrier (3.0 kN) at 12 m. A concrete backstop at 19 m | Break the bricks, brake before the backstop | Gear, and the spread as a brake after the break |
| 5 | Skip and Dunk | 26 x 6.5 m | A ledge 3 m high. A low ceiling. A bounce pad on the floor at 12 m. A wood shutter (2.4 kN) on a shelf at 24 m | Stay low, skip off the pad, break the shutter, land whole | Materials: Rubber skips, Dough stops dead. It shows the material switch |
| 6 | The Big Wall | 36 x 9 m | A tower 4 m high. Glass (1.6 kN), a bounce pad, timber (2.8 kN), a big brick wall (3.8 kN), a foam mountain | Break all three in one launch, land whole | Everything together |

The rigs are data. They are built from the same pieces as the room builder
(plank, peg, spike board, bounce pad, fan), plus three Range pieces: a
barrier, a target and foam.

## 5. Launchers and gear

Two launchers with two identities (the launcher decision, 2026-12-07):

- **Sling, the high lobber** (owned at the start): 18, 22, 26 m/s at a full
  pull, over a fixed stroke of 0.45, 0.60, 0.65 m. Aimed from 0 to 85 deg.
  Its pouch holds Boop upright by his chest (the torso only), and the band
  lets go like a spring, so the load on his chest grows with the square of
  the pull. An over-pull knocks him out through his chest.
- **Spring Cannon, the flat breacher** (free after stage 2): 18, 26, 34 m/s
  over a stroke of 0.30 m, head first along the barrel. Aimed from -30 to
  45 deg. Its piston pushes his trunk (the chest and the hips). An
  overcharge crushes his hips or his legs.
- Neither one is the better one: only the sling lobs above 45 deg (over
  stage 2's divider), and only the cannon aims down and gives 26 to 34 m/s
  head first (stages 4 to 6).
- Both push Boop with a real moving surface. The launch load comes from the
  simulation.
- **Gear, worn on Boop's body, two tiers each (`server/range_progress.py`
  KIT holds the numbers):**
  - Helmet: the head takes 1.6 times, then 2.4 times the load. It adds mass,
    so a tuck hits harder.
  - Kneepads: the legs take 1.45 times, then 2.1 times.
  - Chest pad: the torso and the pelvis take 1.43 times, then 2.4 times.
- **A full pull is always too hard (2026-12-07).** The gear that a player
  owns on a stage holds the launch that the stage needs, not a full pull:
  the launcher's own push knocks Boop out or pops a leg at a full pull of
  either launcher, at every angle (the sling through his chest, the cannon
  through his hips or legs). So the player calibrates the pull on every
  stage, and better gear moves the limit up, never away. The max-gear player
  at the end of the track may clear old stages with ease (the power growth).

## 6. The measures

- **Barrier:** the normal impulse of the whole body into its face, summed in
  each substep. It breaks in the substep where the sum reaches its need. Boop
  keeps the speed that physics leaves him.
- **Crush of a part:** the mean elastic energy of the part for each kilogram,
  as a moving mean over 3 ticks (50 ms), so that a spike of one substep never
  kills. Over the limit on the head, the torso or the pelvis: a knock-out.
  Over the limit on an arm or a leg: the limb pops. Bare limits (measured on
  the stand-in, `server/range_levels.py` PART_LIMIT_JKG): head 40, torso 70,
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
| 1 | $10 | $50 | $5 |
| 2 | $16 | $80 | $8 |
| 3 | $26 | $130 | $14 |
| 4 | $42 | $210 | $22 |
| 5 | $66 | $330 | $35 |
| 6 | $100 | $500 | $55 |

- A failed run on a stage that is not cleared pays the rate times the share
  of the goal reached (0.25 to 1.0). A knock-out and a limb pop pay the same.
  A pull under 2 m pays nothing.
- The first clear pays 5 times the rate. Only a whole Boop clears a stage.
- A failed run on a cleared stage pays half of its repeat prize times the
  share.
- Two rules that a script checks: the next buy is never more than 3 runs
  away, and a failed try on the newest stage always pays more than a repeat
  of an old one.
- The ten buys, in price order: Helmet 1 $15, Kneepads 1 $55, Sling 2
  $60, Chest pad 1 $80, Cannon 2 $115, Kneepads 2 $145, Helmet 2 $150,
  Sling 3 $210, Chest pad 2 $240, Cannon 3 $290. (The draft had Helmet 1
  $30, Kneepads 1 $45 and Kneepads 2 $190: two gaps of 4 runs to a buy.
  Kneepads 2 went from $180 to $145 with the launcher decision: the player
  clears stage 1 sooner and reached stage 5 $5 short of it.)

## 8. The screen, the camera and the controls

- No text and no numbers over the play space. Strain shows on Boop's own
  body: the part warms from 50 to 100 percent of its limit, and the gear
  sparks from 75 percent. The barrier carries its need and the best hit as a
  bar painted on itself.
- **The ghost of the last pull:** a faint stub of the last launch stays at
  the launcher, 1.5 m long. Grey means that it was too soft. Red means that
  it ended in a knock-out or a limb pop. It gives the player a reference to
  calibrate against, with no number.
- **No motion that can cause nausea.** A stage opens on one still frame of
  the whole rig for 1.0 s (dv), then a cross-fade of 0.25 s to the still view
  at the launcher. No pan and no zoom. A click or a key skips it. `Tab`
  shows the still overview again. In flight the camera follows on X and Y
  only, critically damped, with no shake, no roll and no zoom. The view is
  6.8 x 3.825 m (the grin check: the draft's 9.6 x 5.4 m gave a Boop of
  52 px), so Boop stands about 74 px tall at 720p. The launcher sits at
  20 percent of the width, with the Spring Cannon's breech inside the left
  edge. On a fast shot the edge in front of Boop keeps 0.07 s of his flight
  free. In the tally the camera holds still until Boop rolls 6 cm: it does
  not chase the small rock of a body that comes to rest.
- **The frame.** A solid band at the top holds the page's bar, the stage,
  the launcher and material picks, the money and its newest pay line. The
  frames keep the rig and Boop under it, so no control hangs over the play
  space. The run card (340 px) opens on the side away from Boop and from
  the goal that he hit last. Posts every 3 m behind the lane carry a tick
  for each metre of height, and the lane has 1 m boards: a high lob shows
  its height and a fast flight its speed, with no numbers.
- **Controls:** drag on the launcher and release to fire. A right click
  cancels. Hold the left mouse button or Space to spread, release to tuck.
  Keys 1 and 2 or a small icon pick the launcher, from stage 3. Four colour
  swatches pick the material, from stage 5. Space, Enter or R is "Again" or
  "Next" on the run card.

## 9. The three proofs before the owner plays (at 1280x720)

1. **Window, fairness and economy, by script.** On each stage: a weak launch
   fails safely. The right launch clears over a measured band of pull (the
   target is 20 percent or more, the measured band is recorded). A launch
   that is too hard or has no armour gives a real knock-out or limb pop and
   still pays. **A full pull always fails** (the owner's "too hard and he just
   dies"): with each launcher that the stage lets the player pick, at the
   best tier that a player can own on that stage and with the gear that the
   scripted player owns there, a full pull gives a knock-out or a limb pop by
   a real contact (the launch load, the hit, or a hard surface behind the
   goal) at the stage's angle and still pays; a full pull clears at no angle
   of the launcher's range. **Aim counts:** at the right pull a stage clears
   over about half of the launcher's aim range or less (the sling 0 to 85
   deg, the cannon -30 to 45 deg, in steps of 5); the measured aim band is
   recorded. The max-gear player at the end of the track may clear old stages
   with ease (the power growth). A scripted new player clears the six stages
   in 23 runs or more, with each buy at most 3 runs away and no gain from an
   old stage. **Its time:** 7 to 10 minutes at a measured human run time. The
   script itself is faster than a person (it reads nothing and learns the
   angle at once: 13 s a run against the design's 27 s), so its own minutes
   are recorded, not judged (orchestrator, 2026-12-07). **Open:** with the
   two launchers of section 5 the script clears in 20 runs (stage 1 in 2), so
   9.0 minutes at 27 s a run; the rule of 23 runs waits on a decision
   (docs/worklog/opus-range.md section 16.2).
2. **Readability and comfort, automated.** 0 console errors. 60 frames a
   second on the stand-in. Boop 66 px tall or more in flight (his standing
   height at the camera's scale), 70 to 85 px standing at 720p. No text over
   the play space. No shake, roll, zoom or pan. Each buy shows on Boop at
   the next launch. The ghost of the last pull shows on a retry. Each
   barrier break throws 18 to 24 chunks. The Spring Cannon's breech shows.
   The run card never covers Boop.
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
