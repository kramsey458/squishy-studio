# join-1: the first play of the joined build

Branch `join-1`, from main at ceb020c ("State: all four concepts are live together"). 2026-12-10.

Four sessions built four concepts, and each played only its own branch: Your Track (machine-2),
the wrecking ball (wreck-1), runs with picks (picks-1) and the flight you steer (flight-1). This
session played the joined build as a new player and fixed what broke where they meet.

## How it was played

The web preview of this branch (`scripts/build_preview.py`: Pyodide with the compiled core and
the wreck core in WASM), served on this PC, in headless Chromium on the GPU, with real mouse
pulls, clicks and keys. A scratch driver kept one page open and took steps one at a time. Two
fresh saves. Pictures: `.local/lab/join-1/` (not tracked).

What was played, in this order:

1. A new player: the room, the Range, stage 1 cleared, the card's offer.
2. Your Track: a bare flight (39 m), the trace and the pan, a bounce pad at the landing (59 m).
3. Tower Row from the Stages list: blocks broke, the chain paid, the card offered Glass Street.
4. A full run from the Run button: Cardboard Door, Far Field 35 m, then three misses at the
   Skylight Drop. Two picks, the end panel, the pay, a new power. The powers were off after it.
5. The Shop: each class and row. The Booster bought.
6. A steered flight on Your Track with the Pocket Rocket: Up, F, the burn, Down, the pull up.
7. A Platform with a spring on it and the pad after it, then the rocket: he landed on the
   Platform, the spring threw him, the pad and the burn took him to 97 m.
8. A run with a test chain: the Far Field 35 m (bare), Glass Street and Tower Row in a run.
9. A save with money: the Pump at his landing: 40 m became 135 m. The pan ended on Boop.
10. Reload: the save kept the money, the open yards, the run's meta and the machine.

No page error and no console error in any step.

## Broken at the joins, and fixed

- **The blocks of a wreck yard stayed on his track.** After Tower Row, its towers, glass house
  and barrels stood on Your Track, with their fall arcs. They were live: a rocket flight hit
  "the steel" at 24 m/s and he was knocked out. Cause: the track's build returns early and never
  cleared the block world (`server/range_world.py` `_build_level`). Fix: the track clears it.
- **A run's Far Field challenge used his own machine.** The run sends its Far Field challenges
  to the field, and the field is now his track: his bounce pad stood there and threw him. The
  run's flight also became his track's best (100 m with the run's rocket power) and its trace.
  Fix: in a run the machine does not act, the scene shows no pieces and no trace, the machine
  commands say no, and a run's flight sets no track best. After the run his machine is back.
- **The Booster's empty shelf said "No wings".** It says "No booster" now. Its Shop picture
  was a plain box. It shows rockets now: one, two, and a star for the Comet.
- **Three Shop texts named the Far Field.** The player never sees that name now: the field is
  "Your Track". The Glide Suit, the Launch Rail and the Booster say "Your Track".
- **The card of a wreck clear said "Next: the first long stage."** under a button that named
  Glass Street. That note is for the long stages only now.
- **A tip key held from the flight into the card.** Up and Down tip him in flight and pan the
  view on the card. A held key repeats, and the repeat panned the view with no new press. Now
  only a new press pans.

## Added

- **The wreck yards are in the runs.** The six yards join the run's pool as one row each (tier
  1 to 4), with the kit that the yards were played with on the page (both launchers, light gear).
  In a run, the card at a yard says what he wrecked and what the yard needs ("Wrecked 1%. The
  yard needs 15%. 2 tries left."), not "Boop did not reach the barrier".
- **(b) A new player finds each concept.** The card after a launch has "Also open:" with one
  small button for each open thing that he has not tried: Your Track ("build a machine that
  throws him far"), the first wreck yard ("Boop is a wrecking ball: knock it all down") and a
  run ("six challenges, pick powers"). The Run button opens the run's panel, which says what a
  run is. Each line goes when he has tried it (a best on his track, a yard cleared, a run
  played). The card after stage 1 still offers Your Track as its Next button.

## Not done

- **(a) Wreck pieces as placeable pieces on Your Track: skipped, a large job.** The track moves
  its world origin as he flies far (`server/range_far.py`), and the block world would have to move
  with it. The track pays by distance and a yard by what broke: the two need one pay rule. Each
  kind needs a tray picture, a ghost and a Shop row.

## Still open (seen, not fixed)

- The Shop has three rockets: the Rocket ring (a machine piece), the Booster (flight gear) and the
  stage toy Rocket. Each says what it does. They do not clash in the sim.
- The card on his track still says "Odometer ... for Band Crew 1" and the medals are "Far Field"
  medals: words of the old Far Field.
- In a run's Far Field challenge the bar says "Best" with his track's best.
- The arrow keys pan the view up into the sky on the card. A player who presses Up just after
  the landing sees the sky. It is a smooth pan, as designed.
- A save from before this branch can keep a track best that a run set.

## Not played

- Wobbler, Press and Tube, the Whirler and the Stretcher on the page.
- The Twin and Comet Rockets. A stall on purpose (Up was held for seconds, with no stall seen).
- A won run. Hanging Yard, Low Blow, Bounce Alley and Chaos Yard.
- The play room past its first look. The phone (not a target).
- The server suite as a whole, and the desktop server.

## Checks

- `tests/server/test_join.py` (new): the yard leaves no blocks on his track; a run lends a bare
  track and gives his machine back after; each yard is a run challenge.
- `tests/server/test_range_run.py`, `test_machine.py`, `test_wreck.py` (two skip: no native wreck
  core on this PC), `tests/e2e/test_range_logic.mjs` (79 pass, one new line for "No booster"),
  `tests/e2e/test_machine_page.mjs`.
- `tests/server/test_range_flight.py`: 3 tests fail. They are stale from main's machine work, not
  from this branch: Your Track opens at once now (`opens_after` 0, the tests expect 2 and a lock),
  and its yard has no sections (`FIELD_YARD_SECTIONS` 0). This branch does not touch that code.
  The new rule needs a new expectation in those tests. That is left to the machine's owner.
- The Booster's Shop picture draws at each tier in node. It was not seen on the page.
