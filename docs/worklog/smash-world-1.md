# smash-world-1: the world along Your Track breaks

Branch `smash-world-1`, from main at 1fa9c3b. 2026-12-10.

Boop is a wrecking ball in the world itself. The houses of Rooftown and one giant set piece in each
place are blocks of the block world (`server/wreck.py`). They pay with the same rule and the same
card rows as the breakables on the track.

## What breaks

Rooftown (190 m): six houses.

- Each storey has a glass window (or a wood door) in each end wall, between a brick sill and a
  brick lintel. Glass breaks when he flies through.
- Each floor has things in it: crates, barrels, tables with glass, a cupboard, a stack of boxes.
- On each roof: a chimney of bricks and a cap, and barrels, a skylight or an aerial. They break off.
- When 30 % of a house's value is gone, the house comes down. The walls lean out and fall, the
  floors drop, and the sills, lintels and floors become loose blocks.
- The price: the sills and lintels hold until the house comes down. A hit on them stops him and can
  knock him out. The reward: pay, a chain into the next house, and a path through.

The set pieces. Each one stands on legs. He breaks the legs over several launches. The legs that
are gone stay gone in the save. When enough legs are gone, the set piece comes down, the card
says so, and the place changes for the next launches.

| Place | Set piece | Legs to break | After it comes down |
|---|---|---|---|
| Rooftown | Water tower on a roof (235 m) | 2 of 3 | The street is flooded (pond ground) |
| Skip Lake | Dam (1566 m) | 2 of 4 | The lake runs on to the canyon (pond ground) |
| Thermal Canyon | Rock arch (2360 m) | 3 of 4 | A hot column rises where it stood |
| Magnet Junkyard | Scrap tower (3685 m) | 2 of 3 | Its tyres make a bouncy hill |
| Storm Front | Radio mast (7600 m) | 2 of 3 | Its lamp lies in the grass and calls the lightning |
| Cloud Reef | Cloud castle (on the first cloud) | 2 of 3 | Its cloud is free and flies fast |

## How it works

- `server/range_smash.py`: the houses and set pieces, the spawn and drop of their blocks near
  Boop, the "came down" rule, the save, and what changes in each place.
- Blocks are built only near him: a house 20 m ahead, a set piece 40 m ahead. A structure that he
  passed without a touch is dropped. Dead blocks are compacted out of the world. The page stays at
  60 frames a second (16.7 ms) through Rooftown.
- Far off, the page draws each structure whole (`client/src/smash_view.js`). The picture changes to
  the live blocks when they come.
- New materials: rock and water. Water bursts in a blue splash.
- The save keeps `smash`: the legs that are gone and the set pieces that are down.

## How it was played

The web preview of this branch, in headless Chrome on this PC, with a test save. Pictures:
`.local/lab/smash-world-1/` (not tracked).

- `l5_01`: he flies over the water tower and breaks a leg.
- `l5_card2`: the card says "The Water tower came down! The street is flooded." Smashed rows for
  wood, glass and brick, a chain row (House to Water tower) and a combo row.
- `l6_01`: the next launch. The street is under water. The tower is gone from the roof.
- `l8_01`: he goes through a house. Its roof and chimney fly off and it comes down.
- `set_*`: each set piece, seen from the side.

No page errors.

## Not done

- The dam, arch, scrap tower, mast and castle were broken leg by leg in server checks only. On the
  page they were only seen: the test save did not fly that far.
- A head-first hit on a sill knocks him out with nothing broken. This is the price, but it can feel
  like a wall.
