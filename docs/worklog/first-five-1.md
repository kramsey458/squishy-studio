# first-five-1: the first five minutes of a new player

Branch `first-five-1`, from main at 1fa9c3b. 2026-12-10.

The goal: a new player opens the page and does the fun thing in seconds. In five minutes he has
launched Boop, put down a piece that threw him farther, taken a first power, smashed something,
and seen Rooftown ahead. No wall of text, no tutorial screens, no hunt through menus.

## Before

A new save opened in the room. A small Range button led to stage 1 and a busy top bar. A full
pull of the sling knocked a new Boop out at the launch (115 % of the chest limit). The first card
was a wall: the damage body, the meters, the money rows, medals, shop offers and "Also open".

## The shape now

The page starts on Your Track with the sling ready. One step at a time, and one sign for each:

1. Pull. The top bar shows only the distance and the best. A ghost pointer presses on the pouch,
   pulls back and lets go, and dots run ahead. The pull is capped under the launch's hurt limit,
   so the first launch is safe (about 42 m).
2. The card is one line: "Flew 42 m! Best: 42 m." with Again (Space) and Replay.
3. The tray comes with one tile, the Bounce pad, and it pulses. A click on the tile pans to a
   gold ghost of the pad on the track, where he came down. A click near the ghost puts the pad
   there and the view eases home. The pad throws him on (about 51 m).
4. The Glass wall pulses next, with its ghost where he comes down through 1.4 m. He smashes it.
   The card adds "Smashed $10!".
5. Now the first power comes: three short cards (name, picture, one line). The powers wait until
   after the glass: a float power lifted him over the glass wall and the step was lost.
6. The Shop shows with a pulse, and the money with it. The bar shows "Rooftown 190 m · N m to go".
   The machine tab is first: more track, a second pad, a second spring.
7. On the way to the town, each owned pad, spring or trampoline that is not on the track pulses,
   with its ghost where he last came down. With nothing to put down, the Shop pulses again.
8. Rooftown reached (or 16 launches): the game opens. The room, Run, Stages and Goals come and
   pulse until used. That run keeps the short card. The full card and the meters come with the
   next launch.

The step pictures are in `.local/lab/first-five-1/steps/` (00 to 20).

## Cut or hidden in the first five

The room button, Run, Stages, Goals, the stage and launcher pickers, the map, the meters row,
the side log, the odometer, and the card's rows (damage body, wreck list, money, buys, shop offer,
medals, goal, crew, next, "Also open"). The Shop and the money until the glass is done. The bar's
powers until the first power. "Something is out there" news until a place is reached. A lone "In
flight" label with no moves under it (for all players).

All of it comes back when the first five ends. An old save gets no first five. `?start=room`
opens the page as before. A browser under test automation also opens as before, unless the page
asks for `?first=1`.

## How it was played

The built preview in headless Chrome on the real GPU, with a scratch driver that clicks and drags
like a player. Several plays from an empty save. Rooftown came at launch 8 in two plays (about three
minutes of driver time). In one play the driver bought the wrong pieces and stayed at 174 m until
launch 16 opened the game. `preview_smoke.py` passes.

## What still confuses

- The pull cap holds him short in the first five. The first full pull after the opening flew
  about twice as far and knocked him out on landing.
- Boop is small in the start view.
- After the opening the full card is a wall again, and the Shop has many tabs.
- A heavy power can make him fly shorter, with no sign of why.
