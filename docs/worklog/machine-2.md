# machine-2: a loop that pulls, the last flight, height, strange pieces, the whole machine

Branch `machine-2`, from main at 92a099f ("Your Track: the player builds his own machine along a long track"). 2026-12-10.

## 1. The loop must pull

An auto player (a scratch script, not a test) played from a new save: pull 0.7 at 45 degrees each run, the cheapest next step each time, pieces put down at his landings. It takes back pieces that did not act, saves for gear after a knock-out, and saves for track when the flight passes 3/4 of the track. Each change below came from a place where it dragged.

- Prices: each piece has a ladder of 5 steps (one more, then stronger, then one more...). The first steps are cheap ($12 to $60) and the strange pieces start at $180 to $600 (`server/machine.py` STEPS).
- Pay by distance: `$ = 0.45 x d^0.88` (was `0.7 x d^0.74`). A near run pays a little less, a far run pays much more: 32 m $10, 100 m $26, 500 m $107, 1 km $196, 3 km $517. Each far metre still pays less than a near one.
- Track: when his flight passes 3/4 of his track, more track is the first offer on the card ("He flies past your track · More track in the Shop" in the tray). Before this, the auto player bought pieces that it could not put down.
- Gear: after a knock-out the card offers the gear for the hurt part first (as on the stages).
- The tray shows his pieces and the two cheapest pieces in the Shop. A "+N in the Shop" tile opens the Shop.
- The far track steps cost about 3 runs of the pay where they come: 10 km $1300 (was $1900), 30 km $3300, 100 km $9000.

What the auto player did in 60 runs (before the last track price change): first buy after run 1, 500 m by run 8, 737 m by run 14, 1.3 km by run 33, 2.3 km by run 40, 2.76 km at run 54. It bought something after 1 or 2 runs 31 times out of 36. It saved 5 runs twice: a knock-out loop, and the 10 km track at the old price ($1900). It did not reach 3 km: past 2.3 km a stronger piece bent his path, and the pieces after it missed him or tore a limb.

Where it still drags:
- A stronger piece (a strength step) changes his path, and the pieces after it miss him. The auto player then takes many pieces back and drops hundreds of metres. A player moves them instead: the trace shows where. This is the game's skill, but it can feel like a step back.
- After the Big Ramp the auto player got a head knock-out 6 runs in a row (the Crash Helmet is $250, and a knock-out pays half). A player turns or moves the ramp.
- Far out the strange pieces meet him at 40 m/s and more. The Stretcher then tears an arm, and no gear covers the arms.

## 2. The first landing

The server keeps a trace of each run on his track (a point each 0.05 s, at most 900) and his first landing (on the floor or on a platform). It goes in the scene (`range.machine.trace`, about 2 KB). The page draws it as small ink dots and a chalk ring on the ground where he first came down. When he changes the machine after that run (a sign of its pieces and their strength), the dots go faint: the trace is of the old machine. The dots hide in flight. The map strip in the tray marks the last landing too.

## 3. Height: platforms

The Platform (from $45) is a slab on legs, 8 m long, its top 2 m or higher. Ground pieces stand on it: a ghost over a platform goes on its top. Moving a platform takes its pieces along, and taking it back takes them back too. Boop lands on a platform and slides on it (smooth wood, a small bounce). Its ends and its underside push him out: a flight that comes in under its top passes under it. A hard hit on a platform hurts him like any hit. Air pieces keep clear of a platform.

Real sim: a platform at 14 m, 4 m high, catches a bare sling flight (16.7 m, on top). A kicker on it flies him 77 m.

## 4. Strange pieces

Four new pieces that only a soft body allows:
- Pump (ground, from $180): a hose fills him to 1.75 to 2.0 times his air. He floats for 2 to 4.5 s, then the air leaks out of him in a zigzag jet. 128 m (Mk1) to 153 m (Mega) alone.
- Press (ground, from $260): slams him flat. He skids like a pancake at 12 to 24 m/s, then pops back up. 52 m to 80 m.
- Wobbler (ground, from $320): a jelly plate holds him, shakes him at 6.5 Hz, then throws him along its arrow. 77 m to 114 m.
- Tube (air, from $480): sucks him in, squeezes him thin and long through a glass tube, and shoots him out 1.15 to 1.45 times faster (at least 28 to 55 m/s). 116 m to 148 m.

The pump and the press set his air through the same air goal as his own breath (`server/body2_air.py`). Rollers, Stretcher and Whirler stay as they were.

## 5. His machine seen whole

After a run on his track, when Boop is at rest, the view moves back to the launcher at a width that holds the flight's top, then pans to where he stopped. The trace draws itself as the view passes (`client/src/machine_tour.js`). Each move starts and ends at rest, and it never goes faster than about 2.3 view widths a second. Any key, click or wheel ends it, and the follow takes over from where the view is. A flight that fits in one view gets no pan. A 600 m flight: about 8 s.

## On the page (headless Chrome, this PC)

A save with money and the new pieces (a scratch script). A kicker: 74 m, and the pan ran. A platform where the dots were over 3 m, with a spring on it: he landed on the platform at 50 m and the spring threw him to 112 m. Then a pump at his next landing: 173 m. A press: 223 m. A wobbler: 241 m. The pan went back to the launcher, then along the dots past the kicker, the platform and the spring. The first try put the platform where his path was under its top: he passed under the slab, and the dots showed it.

The page run found one bug: the wobbler's jelly read an act's time with no act on, and that stopped each frame. It is fixed. Pictures: `.local/lab/machine-2/play2` and `probe`.

## 6. The old tests

Rewritten to the new design:
- `test_range_far.py` "hello gives the far field": the field is "Your Track", with no yard sections.
- `test_range_far.py` "the field's pay grows with distance": pay by distance, each far metre pays less, a 10 km flight does not buy the dearest machine step.
- `test_range_far.py` "a Zip Rail flight goes past one kilometre": the flight pays about $1150 now. It stays under the dearest machine step (was: under the Sky Rail's $640).
- `test_range_far.py` "a flight is the same at each crew level": launched at 35 degrees (was 40). With no yard pieces the 40 degree flight met no catcher.
- `test_range_economy.py` "the field pays for distance and air time" (was "in bands"): the machine formula. The band tests for the other courses stay.
- `test_range_economy.py` "the viaduct is stage seven": the field is open from the start.
- `test_range_economy.py` "no item needs more than five runs", and the Greenhouse and pose journeys (8 tests): the dream items are the last gear buys, and no item needs more than 5 runs.
- `tests/e2e/test_range_logic.mjs` (2 tests): the Shop's first class is "Machine", then "Moves".

Deleted rule (no test deleted): "a dream item takes 6 to 8 runs of saving". A far flight on his track pays by distance and buys a dream item in a run or two.

Still failing, as before machine-1: `test_range_far.py` "the compiled core gives the flight of the NumPy path" (0.76 m/s against a limit of 0.5). Its own comment says the limits stay (the orchestrator, 2026-12-09).

New tests: `tests/server/test_machine.py` (platforms, the trace and its landing, the sign, the full track, the pay) and `tests/e2e/test_machine_page.mjs` (the platform ghost, the tray, the pan).

## Shared files changed

`server/range_world.py` (the platforms' contacts, the trace in the scene, the pump's and the press's air), `server/toy_backend.py` (3 lines: the machine's air goal), `server/range_progress.py` (the last distance, the card's offers on the track), `client/src/range_mode.js` (the pan), `client/src/range_shop.js` (the Machine class's order), `client/src/protocol.js` (the act kinds), `client/src/hurt_readout.js` (the new pieces' names).

## Not done yet

- The trace shows the last run. It does not predict a run with a changed machine.
- A Zip Rail and glide flight goes 7 km with no machine and pays about $1150: the rails and the wings can skip the machine.
