# wreck-track-1: Boop wrecks things on Your Track

Branch `wreck-track-1`, from main at a395884 ("State: the joined build with the join fixes is
live"). 2026-12-10.

Two jobs. Job 1 played on the page what nobody had played on the joined build, and fixed what was
broken. Job 2 lets the player put breakable things on his own track.

## How it was played

The web preview of this branch (`scripts/build_preview.py`: Pyodide with the compiled core and the
wreck core in WASM), served on this PC, in headless Chromium on the GPU, with real mouse pulls,
clicks and keys. A scratch driver kept one page open. A test save with money. Pictures:
`.local/lab/wreck-track-1/` (not tracked).

The block world has no native core on this PC (no Rust toolchain), so the server tests of the
breakables test the rules with blocks that stand still. Each break, burst and kick was played on
the page.

## Job 1: the joined build, played

Played, and they work: Wobbler, Press, Tube, Whirler and Stretcher on the track (each acted); the
Comet rocket (3.2 km); a stall on purpose (the Tip chip goes red, the arms flail); wreck yards 3 to
6 (one shot each; Low Blow cleared at 77 %); the rocket picture in the Shop.

Fixed:

- The arrow keys could pan the result card's view of the track up into the sky. The look now stops
  while the ground is in the lower part of the view (`client/src/range_pan.js`).
- A run's far challenge showed the player's own track best as "Best". It shows the goal now.
- Old words: "Far Field" in a run challenge's name, the Odometer and Band Crew line on each track
  card, "Far Field medal" on the Goals page. They say Your Track now. The odometer line shows only
  near a crew.
- The Glide Suit's Buy did nothing before the Spread was owned, with no reason given. Your Track
  opens at once now, so a new player met this at once. The Shop locks it with "Spread first".
- Three tests of the old design (Your Track opens at once, its yard has 0 sections), and the
  economy test that found the far track's medals by the old words.

Not played: a won run (6 clears). Three auto-played runs ended at 0, 3 and 3 clears.

## Job 2: breakables on his track

Four new pieces in the tray and the Shop (`server/machine.py`):

| Piece | What it is | Steps (Mk 1, 2, 3) | In the box |
| --- | --- | --- | --- |
| Glass wall | 2 glass bricks wide | 1.8, 2.7, 3.6 m tall | 1 |
| Crate stack | a pyramid of crates | 3, 4, 5 wide | 0 ($25) |
| Blast barrels | barrels in two rows | 3, 5, 7 barrels; kick 12, 17, 24 m/s | 0 ($45) |
| Brick tower | 2 bricks wide | 1.5, 2.25, 3.0 m tall | 0 ($35) |

They use the tray, the ghost, move and take-back of the other pieces. A breakable stands on the
ground or on a Platform. Each one is a structure of the block world of the wreck yards
(`server/wreck.py`, `server/wreck_pieces.py`): the same materials, the same breaks, chains and
combo. It stands whole again at each launch and after each change to the machine.

The pay rule (one line on the card): what breaks pays $1 for each unit of its material's value
(glass 1, crate 1.5, barrel 3, brick 0.5); a block that only falls pays 60 % of it. The chain and
the combo add their extra as in the yards. It pays beside the distance, and half when he is hurt
(`server/range_progress.py`). The card shows "Smashed +$X", one chip for each material, and the
chain and combo rows.

A blast barrel's first burst throws him on along the track and up (35 degrees, the kick of its
step). Each later burst of the same barrels gives 30 %. The way is the same each time: the player
chose where the barrels stand. Its push arrow shows while he builds.

The blockers of join-1, solved:

- The moving origin: at each far rebase the blocks, the ropes and their places move with the
  solver (`WreckWorld.shift`). The scene and the report give true places, and the page adds each
  snapshot's origin to each block (`client/src/wreck_view.js`).
- The floor: the block world gets one floor under the breakables (10 m before the first to 60 m
  past the last) and a slab on each Platform that holds one. A block that falls 30 m under the floor
  goes.
- A tray picture and a ghost for each kind: the ghost is the piece's real blocks, from HELLO.

## What the page showed

- A row on the ground: glass, crates, barrels, tower. A low cannon shot smashed the glass (7
  broke) and the crates (2 broke, 4 fell): $14 smash and $2 combo beside $5 distance.
- The barrels at his landing: 51 m, and the glass wall at 40 m smashed ($43). The same launch with
  no barrels: 31 m ($10).
- Three Big barrels, three Mega glass walls, three Big crate stacks and two Big towers (161
  blocks): the blasts threw him to 95 m ($81, with a chain of four). The glass knocked him out (no
  helmet).
- The page stayed real time with 161 blocks: 60 ticks a second, two one-second dips to 0.94 and
  0.95 while three barrel stacks burst.
- After Space the blocks stand whole again (73 blocks with the debris, then 36).
- A Comet flight of 3.4 km past several origin moves: the report's places were true, and the
  breakables at 1.5 km and 2.5 km stood at their places.
- A brick tower on a Platform stands on its slab.

## What is left

- No breakable was hit after an origin move: the Comet flight is timed by keys and does not
  repeat, so no flight was aimed at one. The shift is tested on the server with blocks that stand
  still.
- A breakable in a jelly hill stands in the hill's picture (the hills are a band of the far
  field). Nothing stops the player from putting one there.
- A grabbed breakable shows its ghost, and its real blocks stay at the old place until he lets go.
- A Big glass wall can knock him out at 28 m/s with no helmet. This is the hurt model as it is.
- Two cases of `tests/server/test_range_economy.py` fail on main too (the dream items come before
  the end; the pose stages of the average player). They are not changed here.
