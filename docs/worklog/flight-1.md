# Worklog: flight-1, the flight you steer (2026-12-10)

The design is `docs/RANGE.md` section 14. The wire is `docs/PROTOCOL.md` §10.11.

## What changed

- `server/range_pilot.py` (new): the tip keys, the stall, the swept wing, the booster tiers and the
  pilot's snapshot extension `0x0105`.
- `server/range_flight.py`: the wing reads his real body. A key sets the wing's angle. The stall is
  real with a key and absent with no key. On the long courses a flail of his limbs and a lost limb
  cost lift. A puff makes the wing bigger. The glide tiers have `control` and `stall`.
- `server/toybox.py`: the rocket burns while its key is held. It has a fuel store. The booster of
  the kit stays on his back when it is empty.
- `server/range_progress.py`: the kit row `booster` (Pocket, Twin and Comet Rocket).
- `server/range_world.py`: the commands `range_pitch` and `range_burn`, the booster at the launch,
  the swept wing, and the stall flail on his body.
- Page: the arrow keys and the held burn (`range_mode.js`, `room_build.js`), the Tip and Boost chips
  with a fuel tank (`range_flight_ui.js`), the lamp rings and the bigger flame on the rocket
  (`body_toys_view.js`), and the first flight's keycaps (`flight_hints.js`).

## Decisions

- The tip keys are Up and Down, not W and S: S stays the Brace and no key changes its job. Each
  arrow key also spreads him, so a new player needs one key, not two.
- Up holds the angle of the most lift, not the stall: before, a full Up was a deep stall and he
  went lower. Up also holds his nose against the reflex, so a held key keeps the climb.
- No stall with no key: the wing of before flies past its stall angle with no key, and a real
  stall there took the plain glide from 145 m to 90 m.
- No stall in rising air (a fan, a chimney): the air there is steep and gave a false stall.
- The swept wing: over 46 m/s the Far Field pins his arms. A fall from 300 m passed that speed, the
  wing never opened again, and he hit the ground at 48 m/s (knocked out, with no way out). With a
  tip key his arms now open halfway at any speed. After this change the six top-kit flights all
  landed whole.
- Booster prices: $140 / $390 / $700 gave the Comet Rocket 6 runs of saving (the limit is 5).
  $150 / $400 / $600 keeps each rule of `tests/server/test_range_economy.py`.
- The flutter cost: at first a flutter over 0.25 m/s cost lift. The wobble of his body after a
  launch is up to 1 m/s, and it took up to 60 % of the lift. The flail of a hit on a wall is 13 m/s.
  Three hurt tests then failed: a stage flight with Space held no longer broke the leg or tore the
  arm. Now a flutter under 1.5 m/s costs nothing, and the short stages keep the wing of before. A
  tearing limb costs no wing, only a lost one.
- The pilot's extension goes out only when it shows something (a spread, a key, a stall or a
  rocket): a plain flight sends the snapshot of before.

## Measured (the compiled core)

- The ramp table is in `docs/RANGE.md` section 14: from 163 m (start) to 11.4 to 14.4 km (top kit)
  for a fair player. With no key, 46 m to 2.6 km.
- The Brick Viaduct: the steered dive cleared 10 of 12 launches, the release of Space 7 of 12.
- The page: one Far Field flight on the local server and one on the web build (Pyodide with the
  compiled core), with real key events. No page error. All four keycaps were learnt and went away.

## What failed, as measured

- Before the swept wing, 3 of 6 top-kit flights ended in a knock-out at the landing.
- With the Comet Rocket, a scripted player that burns nose up at a 34° launch looped and landed at
  459 m (before the swept wing). A player who sees the loop lets go of Up.
- With one long burn at the start, the Comet Rocket gave no more distance than the Twin Rocket kit
  (8.2 km against 8.1 to 11 km). The gain comes only when the player keeps fuel for later.
- Three tests fail. None is from this work. Two fail on the base (0df3937) in the same way:
  `test_range_open.py` Long Hall "fan and balloons" (the NumPy path) and
  `test_range_far.py::test_a_flight_is_the_same_at_each_crew_level_until_the_far_bands`. The third,
  `test_range_far.py::test_the_compiled_core_gives_the_flight_of_the_numpy_path_on_the_far_field`,
  was skipped on the base (no compiled core there). Its own comment records this failure, with the
  same 0.37 m and 0.76 m/s.
- `test_room_build.py::test_thirty_pieces_around_boop_keep_the_tick_inside_the_frame` fails on this
  computer: p95 22 to 24 ms against 11 ms, the same on the base. It is a timing on the NumPy path.

## Open

- The Far Field's pay is almost flat past 700 m. A 10 km flight gives a best, not much money.
- Good flights at the upper tiers reach the run's limit of 300 s (5 minutes). That is long. A
  faster gale or a shorter limit would make a top flight 1 to 2 minutes, but the Far Field's pay
  table (`tests/server/range_economy.py` FAR) is measured on the flights of now.

## Pictures

In `.local/lab/flight-1/` (not tracked): `web_03_burn.png` (the burn on the web page),
`web_02_caps.png` (the first keycaps), `f2_07_empty.png` (the empty rocket on his back),
`f1_04_burn.png` (the chips lit in a burn).
