# join-3: the new start played into the breakable Rooftown

Branch `join-3`, from main at 1074f70. 2026-12-10.

The job: play the joined build (first-five-1 and smash-world-1) from an empty save as a new player,
from the first pull to some launches after Rooftown. Fix what breaks or confuses the first minutes.

## How it was played

The built preview in headless Chrome on the real GPU, with a scratch driver that drags the sling,
clicks the tiles and the gold ghosts, buys in the Shop and picks powers like a player. The pages
start with `?first=1` (an empty save). Pictures: `.local/lab/join-3/` (not tracked).

## What was broken or confusing

Four full plays from an empty save, and two plays from a save just before Rooftown.

- The first five worked: a 42 m first launch, the pad, the glass, three picks, the Shop.
- The arrival was a knock-out. The first full pull after the cap flew to 196 m and landed
  "Knocked out on the pond" in front of the first house. No house was hit.
- The arrival card piled up: the knock-out, the new place and "New in the Shop" on one card.
- After the opening, the whole bar came at once: Run, Stages, launchers, the material, the
  drawer, the map and Field.
- The bar read "0 m" in flight during the first five. The distance only drew with the map.
- The power picks opened over the Rooftown card on the same launch.
- The pond takes him at 151 m to 175 m. With the capped pull he stopped there again and again,
  so the opening waited for all 16 launches.
- Boop was about 25 px tall at the sling.

## What changed

- Safe landings at the start. The client sends `soft` with the launch. The server raises his
  hurt limits by that factor and lets no limb break in flight. It is 2 in the first five, then it
  falls over the next five launches to 1. Arrivals at 196 m and 202 m had no knock-out.
- The cap grows. After the opening the pull cap goes from the start cap to the full pull over
  three launches. No more jump to a double flight.
- An early opening. Three town launches in a row with less than 2 m of new best open the game.
- The full game opens in three steps, two launches apart. Step 1: the shop only. Step 2: the Room,
  the Goals and the bar line "Water tower 235 m · break 2 legs". Step 3: Run, Stages, the
  launchers, the map and the rest. The opening card says nothing new.
- On the first reach of a place the card stands alone: "Rooftown! Flew 202 m. Smashed $26!".
  The picks wait and show at the sling after Again.
- The bar names the next set to bring down (the water tower) with its own icon, after the town.
- The bar counts the distance in flight with the map hidden.
- The start view of the track is 22 m wide (was 26 m). Boop is larger at the sling. There is no
  zoom step: the flight view grows from this frame.

## What still confuses

- The pond is still a wall at about 175 m for the start kit. The early opening helps, but a new
  player can see three flat launches in a row.
- Six launches after the opening the soft landing is gone. He then knocks out on a house window.
  The full card offers the Hard Hat. That is the normal game, but it comes fast.
- Boop at the sling is larger but still small (about 30 px). A narrower view meets the top bar.
- Not played: a hit on the water tower legs, a sill knock-out on purpose, the Room after step 2.
