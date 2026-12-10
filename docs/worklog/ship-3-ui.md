# ship-3-ui: the read-outs and the cards of ship-3b (2026-12-09)

A real-GPU picture run of `ship-3b` (ad55760) found faults in the read-outs and the cards. Each one
was a "what is happening?" moment. This branch fixes them in the order of the orchestrator's list.

## 1. The meters follow the held pose

On the Gong with S held in the pull, the marks stayed those of no pose: the red mark sat left of the
green mark, and nothing could turn green. Two causes:

- The server had one table (no pose). A braced body takes a hit in his own parts: his head load at
  16 m/s is 54.5 J/kg braced and 20.3 J/kg with no pose.
- The page got new marks only at the start of a run or on a scene change. An act key in the pull did
  not change the scene.

The fix:

- `tests/server/measure_impact_load.py --poses spread,ball,brace,air` measured one table for each
  pose in the real sim (the same hits, with the key down from the launch; the balloon on from just
  after the launch, because a launch gives a fresh balloon). They are in
  `server/range_impact_load.json` under `poses`. The table with no pose did not change.
- `server/range_meters.py marks` sends the marks of each pose that he owns (`marks.poses`). The red
  mark comes from the pose's own table. The green mark comes from the table with no pose and the
  pose's gain on a goal (the brace: `BRACE_SMASH`). The goal's measure is the impulse of the hit in a
  short window, and the pose does not change it much. On the Gong a braced hit at 14.3 m/s read
  5210 N with the gain 2, and the table with no pose gives 2 x 2760 N there. The brace's own table
  (the peak on a rigid wall) gives 6660 N at 14 m/s with no gain: its green mark would be at 5 m/s,
  and the real runs do not ring the gong under 14 m/s.
- Each hit keeps the pose that he held (`HitMeter.pose`, from `RangeWorld._meter_pose`).
- The page takes the marks of the pose that is held now (`range_meters.js marksFor`, `range_mode.js
  heldPose`), in the pull and in flight. After the run, the marks of the pose of the run's hit. The
  scale does not move when a key goes down (`scaleMax` takes the marks of each pose).

On the Gong (lent kit, preset 1): no pose has red 23.5 m/s and green 26.5 m/s. The brace has green
13.1 m/s and red 16.9 m/s. The real runs: a braced launch at 14.3 m/s rings the gong whole, one at
17.6 m/s knocks him out, and no pose at 22 m/s does not ring it
(`tests/server/test_range_poses.py`).

## 2. Red means "a hit hurt him"

The speed bar was red on runs that ended whole (the Viaduct clear at 29 m/s, the first Far Field
flight). The meaning of record now:

- The red mark is "a hit on a hard surface at this speed hurts him". It is a mark. The speed bar's
  fill is never red: plain, and green past the green mark.
- The hit bar's fill is red only when that hit hurt him. It is green only for a hit on the goal that
  met its need.
- A run that ended whole has no red bar on its card.

Tests changed by this rule (the owner's order, through the orchestrator): in
`tests/e2e/test_range_meters.mjs`, the speed bar test expected the tone "hurt" past the red mark (now
"break": never red), and the hit colour test expected green for a hit past the need on any surface
(now only a hit on a goal). The rest of the file is as it was. New tests: the marks follow the held
pose, a hit keeps its pose's marks also on the card, and a whole run has no red.

Not changed by this branch: `tests/server/test_range_readout.py::test_short_miss_place_and_reach`
fails on ad55760 too (0.11 against 0.1).

## 3. A failed try always says what happened

On the Gong, the High Pad, the Rampart and the Long Hall a failed try with no hurt showed no panel:
the strip's label was the only fact, and it was small. The panel now has a row of its own for a miss
(`hurt_readout.js missFacts`, `hurt_readout_view.js` `.hr-miss`): the goal's picture, one plain line
and one bar on one scale. No advice (the card is an info panel).

- Too soft: "Hit the gong with 2.8 kN. It needs 5.2 kN." The bar is the force, with the need's mark.
- Short: "Stopped 3.4 m short of the glass, after a hit on the wall." The bar is the way from the
  launcher to the goal's near face.
- Over or under: "Flew over the glass and stopped 2.0 m past it." The bar is full, with the goal's mark.
- Above: "Hit the ceiling above the glass."

## 4. Again and Next stay on the page

The Viaduct's dive gave seven medals at once, and the card pushed Again off a 1920x1080 page. Two
changes: three or more new medals fold into one row of their pictures with their count and their sum
(`range_goals.js cardMedalsModel`, `MEDALS_FOLD`). And the card is never taller than the page under
the band: a long card scrolls inside, and its actions stay at its foot (`ui_css.js .rg-card
.rg-actions`, sticky).

## 5. The High Pad knock-out with no card after 1.5 s

Found by reading the code. The 20 tries on the page were not run: the PC stopped all runs on
2026-12-10 (the owner's PC restarted). They are to run on the Mac lab or when the PC is free.

No path leaves a knock-out with no card. At the break the hurt look hides the card (`rg-wait`,
`range_look/hurt.js _card(true)`), and each frame `cardMayShow` lifts it:

- at 1.8 s after the break at the soonest, once the page sees him at rest (under 0.35 m/s) for 0.6 s;
- at 4.5 s after the break when he is slower than 2.5 m/s (a twitch or a jiggling pad can keep the
  rest count at 0);
- at 14 s after the break in all cases (a limp body that still flies on a long course).

A new run, a new stage and the seat clear the wait (`clear()` calls `_card(false)`). The look's update
runs each frame while the Range shows. Only a hidden tab (no animation frames) holds the card back.

On a course the server tallies a knock-out when he rests, so the card comes 0 to about 3 s after the
tally. The ship-3 picture was taken 1.5 s after the tally. That is inside the wait, so it fits the
designed behaviour. Not changed: the card's wait is tested (`tests/e2e/test_range_look_hurt.mjs`), and
a shorter wait would put the card over a body that still moves.
