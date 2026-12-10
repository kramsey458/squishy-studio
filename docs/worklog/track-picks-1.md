# track-picks-1: stacking powers on Your Track

Branch `track-picks-1`, from main at a0c053a. 2026-12-10.

The powers of the runs come to Your Track, the main game. Each launch is now a build: his machine,
his powers, and what he smashes. The run mode stays as it was.

## How it plays

1. Gold flags stand along his track: 25 m, 50 m, 85 m, 130 m, 190 m, 270 m and on, farther apart
   as they go (23 flags, to 100 km). The next flag is bright and its pennant waves. A passed flag
   is pale.
2. A flight past a flag for the first time gives a pick. One launch that smashes $5, $15, $35, $70
   and more of his breakables for the first time also gives a pick. A long flight can pass two
   flags: two picks wait, one after the other.
3. The pick shows in the place of the run card: three cards, each a picture, a name, a few words
   and tags. A card can say "Pair: Kite" (a pair with a power that he has), "Catapult with your
   Spring" in gold (a pair with a piece on his track) or "Try it with a Fan" (the piece to try).
   Keys 1, 2, 3 or a click take it.
4. The powers stay on Boop for all later launches and stack. His body carries one mark for each.
5. The top bar shows "New power at 130 m or smash $35", his powers as small pictures, and the
   names of the pairs that act now. A click on a power switches it off or on (between launches).
   So a power that does not suit his machine now is no trap. With more than seven powers, the
   pictures overlap and the text is shorter ("Next power 130 m"), so the bar stays on one line.

## The powers on his track

All the run's powers but Spare Boop (it gives tries). Eight new powers act on his machine and his
breakables (`server/range_powers.py`, rows with `"track": True`; they are not in a run's pool):

| Power | What it does |
|---|---|
| Smash Rush | each block that he smashes pushes him on (1.5 m/s, at most 30 m/s a flight) |
| Echo | the throw of each machine piece comes again at his next landing |
| Overdrive | each piece acts 1.3 times harder; his body is a bit frailer |
| Pinball | each piece acts 25 % harder for each piece before it in the flight |
| Homing | a pull to the next piece of his machine ahead (18 m) |
| Big Boom | blast barrels throw him 1.8 times harder |
| Quake | a hard landing breaks the blocks round him |
| Kaboom | his first smash of a flight blows up round him and throws him on |

New pairs: Pinball Wizard (Echo + Pinball), Avalanche (Smash Rush + Snowball), Heat Seeker (Homing
+ Second Wind), Meteor (Quake + Anvil Boots), Fireworks (Kaboom + Big Boom), Redline (Overdrive +
Daredevil), Freight Train (Smash Rush + Lead).

Piece pairs (`server/track_picks.py` PIECE_PAIRS, 25 of them): a power and a piece on his track
make the piece act harder. A heavy Boop loads a spring deep (Lead + Spring: Catapult), a balloon
Boop rides a fan (Helium + Fan: Hot Air), an icy Boop takes a ramp (Ski Jump), a flat Boop goes
through the rollers (Flatbread), and more. The pick draws a power that pairs with a piece on his
track 2.5 times as often, so the offer speaks to the machine that he built.

## What the real sim did (server, compiled core, one aim, cannon 0.6 at 30 deg)

| Machine and powers | Distance |
|---|---|
| A spring at his landing, no power | 132 m |
| The same with Lead | 71 m: the heavy Boop lands short and misses the spring |
| The same with Echo | 373 m: the spring's throw comes again at the landing |
| The same with Echo, Pinball and Overdrive | 726 m |

Lead is the clearest case of what the design wants: the machine that worked stops working, and he
must move the spring.

## On the page (headless Chrome, real GPU, the web preview)

| Save and powers | Distance |
|---|---|
| New save, first launch | 39 m: the first pick shows (Padded, Helium, Kaboom) |
| Machine save (spring, glass, crates, barrels, kicker, tower at the landing), no power | 71 m |
| The same with Lead | 88 m, with Catapult and Battering Pad |
| The same with Echo, Pinball and Overdrive | 425 m, four picks in a chain |
| Smash Rush, Kaboom and Big Boom on top | 578 m |
| Homing and Echo only | 152 m |

The smash mark ("You smashed $70 in one launch") gave a pick. The pick by key and by click, and
the switch of a power by a click on its picture, worked. No page errors. Pictures are in the lab
folder of this branch (play1, play2, play3).

## Not done or not seen

- The breakables do not run on the server sim here (no native wreck core), so Kaboom, Quake and
  Smash Rush were seen only on the page.
- The puffs of Kaboom, Echo and Quake were not caught on a picture.
- No balance work: the numbers are first guesses, and the distances go absurd on purpose.

## Homes

- `server/track_picks.py`: the marks, the pick, the save, the piece pairs, and the hooks of a
  flight (Homing, Smash Rush, Kaboom, Snowball on smashes, Echo, Quake).
- `server/range_powers.py`: the eight new powers, their fields of `Fx`, the new pairs.
- `server/machine.py`: `MachineRun.mk_now` (a piece's numbers with his powers' factors) and the
  Echo's queue.
- `server/range_world.py`: `_pw_on()` (a run, or his track with powers), the hooks' calls, the
  scene's `tpicks` and `tpfx`, the commands `range_run` op `tpick` and `ttoggle`.
- `server/range_progress.py`: `tpicks` in the save.
- `client/src/track_picks.js`: the bar, the pick panel, the gold flags, the puffs of Kaboom, Echo
  and Quake, and the pictures and body marks of the new powers.
- `client/src/range_run.js` `addArt`, `client/src/run_marks.js` `addLooks`: one hook each.
- Test: `tests/server/test_track_picks.py`.
