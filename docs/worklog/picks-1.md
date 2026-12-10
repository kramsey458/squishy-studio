# Runs with picks (branch `picks-1`)

The owner approved this concept on 2026-12-10. His words decide:

- "i want there to be an element of freedom when deciding choices, there shouldnt just be 1 preset
  way, its up to the players choice/creativity to meet the objective through a variety of means."
- "the skill is the choice": no tight timing windows.
- "remember in learn to fly we get absurd ... lets have some of that absurdity present in a fun way
  that also takes advantage of boops physics. be creative with it".
- "a game where i show my friend and the first thought is how do i play this or what do i do is
  bad." Hard is fine. Unclear is not.

## How a run goes

1. In the Range, the top bar has **Run ›** (a gold ring until the first run). A press opens a short
   panel: six challenges, three tries each, pick a power after each clear, the powers stack.
   Enter starts.
2. A run is six challenges from the Range: stages, courses and the Far Field with a distance to
   beat. The tiers go up: 1, 1, 2, 2, 3, 4. A run has one Far Field challenge at most. The first
   run of a player starts at the Cardboard Door.
3. The top bar shows the challenge (name and goal), the chain as dots, the tries left as red dots,
   and his powers as small pictures. A pair that he has shows its name in gold.
4. A miss shows the usual card with "2 tries left" and **Try again**. R in a flight ends the launch:
   it is a try.
5. A clear opens the pick: three cards at the right side, each a picture of Boop with the power, a
   name, a few words and tags (+ Break, − Far...). A card that makes a pair says "Pair: Kite". A
   pointer on a card puts its mark on the 3D Boop. Keys 1, 2, 3 or a click take it. The next
   challenge opens at once, and Boop is changed in the seat.
6. Three misses, or the sixth clear, end the run. The end panel: "Run over" or "Run won!", the
   run's name ("The Rocket Blimp Boop"), cleared N of 6, his powers, the pay, the new powers.
   **New run** (Enter) or **Back to the Range** (Esc).

## The powers

26 powers. 14 are in the pool at the start. The others come two clears at a time, at the end of a
run (`UNLOCK_ORDER`). Each power changes the body, a world rule, or adds a hook. The solver does
the rest:

| Power | What changes | Good | Bad |
|---|---|---|---|
| Puffed, Helium | Body 2's breath (air 1.4, 1.8): his true size, the gas spring, the lift | far, reach | break; Helium rises into lintels |
| Pancake | air 0.58: flat, splats, slides, skims. Round in the launcher, flat when he leaves it | far, tough | reach |
| Lead, Feather | mass x2, x0.6: launch speed, hit gain, the air's push | break / far | far / break |
| Super Bounce | restitution 0.94, splat 0.3 | far, reach | tough |
| Sticky | restitution x0.1, friction 2.4, a stop on contact | reach, tough | far |
| Ice Skin | friction 0 | far | reach |
| Wobbly, Hard Shell | the shape spring (omega0), the joints, the plastic set | tough / break | break / tough |
| Iron Head | head limit x3, the body a bit weaker | break, tough | |
| Stretchy | limb tear x2.2, long joints | tough | |
| Daredevil | launch x1.25, all limits x0.75 | break, far | tough |
| Padded | all limits x1.5, mass x1.3 | tough | far |
| Pogo | each landing kicks him up (3.5, 5.5, 7.5 m/s) | far, reach | |
| Second Wind | a push at the top of the flight | far, reach, break | |
| Magnet | pull to steel and brass pieces (beams, bells, gongs) | reach | |
| Snowball | each break adds air and mass | break | |
| Moon Air, Anvil Boots | a part of gravity off (0.45) or on (0.6) | far / break | break / far |
| Web Wings | the glide suit and the Spread pose, lent | far, reach | |
| Tailwind | wind 26 m/s at his back (faster than his launch: a push, not a brake) | far, break | |
| Super Ball, Battering Ram, Big Lungs | a pose lent and made stronger (ball bounce 0.97, brace x3, lung x3) | | |
| Spare Boop | one more try at each challenge | | |

Pairs (`COMBOS`): Hockey Puck (Pancake + Ice Skin), Superball (Super Bounce + Pogo), Wrecking Ball
(Snowball + Lead), Kite (Helium + Tailwind), Moon Glider (Moon Air + Web Wings), Blimp (Helium +
Lead), Drill (Iron Head + Battering Ram), Grapple (Sticky + Second Wind). The pick draws a partner
of a power that he has three times as often.

What the pairs did on the compiled core (one aim each, no player skill; distance in metres):

| Pair | Where | The pair | Each part alone | None |
|---|---|---|---|---|
| Superball | Far Field, cannon 0.85 at 28 deg | 125.6 m | Super Bounce 59.9, Pogo 90.0 | 59.8 |
| Kite | the same | 598.9 m, 20 s in the air | Helium 164.9, Tailwind 90.0 | 59.8 |
| Moon Glider (Space held) | the same | 1995 m and still flying at 60 s, 122 m up | Moon Air 138.3 | 59.8 |
| Wrecking Ball | The Big Wall, cannon 0.95 at 5 deg | last wall hit 2246 N | Lead 1834 N, Snowball 1829 N | 1815 N |
| Blimp | The Big Wall, cannon 0.65 at 5 deg | clear, last wall 2142 N, 5.6 s up | Lead: no clear; Helium: clear, 1956 N, 2.5 s | no clear |

- Kite and Moon Glider are the jackpots of the Far Field: absurd distance, as the owner asked.
  Moon Glider glides as long as Space is held (3.78 km after 90 s on the page). If that is too
  much, the fix is one rule: count the glide's lift in `NET_FALL_MIN_G`.
  The Field is built for it (its landmarks go to 100 km). In a run, R ends the flight as a try,
  and a far challenge is judged on the distance at that moment.
- Battering Ram alone turns a miss of the Brick Wall into a clear (1743 N, then 3108 N with the
  brace). The Drill did the same as the Ram at that pull: its head guard shows only at hits that
  knock out a plain head.
- Each power had a cost in a measure: Lead fell short of the Big Wall and the Brick Wall at a
  weak pull, Helium rose into the Cardboard Door's lintel and popped, Second Wind and Daredevil
  knocked him out at a full pull, Feather tore at the cannon. The pairs Kite and Moon Glider are
  far pairs: a run has one Far Field challenge at most, and the other five are stages and
  courses.
- Hockey Puck (Pancake + Ice Skin) slides 100 m and stops: the Field's bouncer box (100 to 110 m,
  0.22 m high) stops a flat Boop. That is the Field's ground, and other work owns it. Grapple
  knocked him out at a full pull on the Field. Both need another place to shine.

## What stays between runs

- Money: each cleared challenge pays by its tier ($15, $30, $55, $90), and a won run $100 more.
  A won run pays about $335. It goes to the wallet and the Shop as all pay does.
- New powers: each run adds one power for each two clears.
- A best run of 3 clears or more: each run starts with a free pick.
- The browser's save keeps `runs`, `best`, `wins` and `unlocked` (`run_meta`).

## Homes

- `server/range_powers.py`: the powers, the pairs, the sum of a run's powers (`Fx`).
- `server/range_run.py`: the run's rules (chain, tries, judge, pick, pay, meta).
- `server/range_world.py`: the hooks (section "Runs with picks"), the command `range_run`.
- `server/toy_backend.py`: one line, the material's numbers through `params_for`.
- `client/src/range_run.js`: the Run button, the run's row in the bar, the panels, the pictures.
- `client/src/run_marks.js`: the marks on his body in 3D, the skin paint.
- `client/src/range_mode.js`: the wiring. `client/src/range_logic.js`: the pay word.
- The wire: docs/PROTOCOL.md section 10.11. Test: `tests/server/test_range_run.py`.

## Decisions

- **The paint is page-only.** The server's frost and glue channels change his contacts: a frost
  paint on the server knocked him out in the launcher. Ice Skin and Sticky paint the skin on the
  page.
- **A flat Boop is round in the launcher.** A pancake (air 0.58) in the cannon tore his legs, and a
  Hockey Puck blew up the solver. He goes flat when he leaves the launcher.
- **No rise for ever.** Helium with Moon Air flew 5.7 km and 349 m up. The breath's lift and the
  moon now leave him 15 percent of his weight (`NET_FALL_MIN_G`): he floats down.
- **Tailwind is faster than him.** At 12 m/s the wind was a brake for a 22 m/s Boop. At 26 m/s it
  pushes.
- **One Far Field challenge in a run.** Two made the run feel the same.
- **The run lends its own kit.** Each challenge has the kit of its stage's test kit, or a fixed
  kit on the Far Field. The Shop and the material buttons hide in a run.

## Checks

- `tests/server/test_range_run.py` (new). `test_range.py`, `test_range_economy.py`,
  `test_range_carry.py`, `test_range_open.py`: 91 passed, 1 expected fail, with the run code in.
- The page: runs played in real Chrome on the built preview, on the compiled core, by a script
  with real mouse pulls and keys and no knowledge of the powers:
  - Run 1 (a new save): Cardboard Door, Far Field 35 m, Skylight Drop, Brick Wall, Float. Cleared
    4 of 6 with Second Wind, Lead, Helium and Tailwind ("Windy Blimp"). Paid $90. Snowball and
    Moon Air came into the pool.
  - Run 2 (the same save): a free pick at the start. Updraft, Cardboard Door, Gong, then three
    misses at the Wall Kick. Cleared 3 of 6. Paid $60. Stretchy came into the pool.
  - Moon Glider with Space held (the test hook): 3.78 km and 123 m up after 90 s, still gliding.
  - No page error in any session.

## Not done yet

- Hockey Puck and Grapple need a place to shine (see above).
- The toy box tray stays in a run, with the player's own toys. Its balance in a run is not
  checked.
- The material buttons hide in a run, but a material that he picked before the run stays.
- The 3D preview of a power (the pointer on a card) is small at a stage's zoom. The card's picture
  carries the meaning.
- The Drill's head guard is not measured at a pull that knocks out a plain head.
- New courses (wreck-1) join the pool as one row each in `CHALLENGES` (`_course(key, tier)`).
- Desktop only, as asked. No phone layout.

## Pictures

`.local/lab/picks-1/` (not tracked): `play1/` and `play2/` are whole runs on the page.
Look first at `play2/r0_c4_float_t0_closeup.png` (Boop late in a run with four marks),
`glide/far160_moon_wings_end.png` (the Moon Glider at 3.78 km),
`play1/r0_pick2.png` (a pick with a pair), `play1/r0_start_panel.png` and `play1/r0_over.png`.
