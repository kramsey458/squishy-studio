# machine-1: his own machine on his own track

Branch `machine-1`, from `ship-4` (1687d93). 2026-12-10.

## What changed

The player stops solving hand-made stages. He builds his own machine on his own long track.

- The Far Field is now "Your Track". It opens from the start. Its yard has no course fan, pads or cushion now: the track is his.
- A new player plays stage 1 once (it teaches the pull). Its clear offers "Your Track" on the card (Space). After a reload with stage 1 cleared, the Range opens on the track.
- The gold "Your Track" control in the top bar goes there at any time. The old stages stay in "Stages".
- On the track a tray at the bottom holds his pieces. He picks a piece, sees a ghost (green: it fits, red: it does not) and a push arrow, and clicks the track. He drags a placed piece to move it. He drags the gold dot at the tip of its arrow to aim it. A right click or a drop on the tray takes it back.
- A strip in the tray is the whole track: the view window, his pieces, his best. A click on it takes the view there. A held piece near the page's edge scrolls the view.
- The machine stays between runs and is in the save (`machine` in the wallet's save blob).
- Each run pays by distance (`0.7 x d^0.74` dollars) plus a little for air time. A knock-out pays half.
- The Shop has a "Machine" class: more track, one more of a piece, stronger pieces (Big, Mega). The card offers the cheapest next step after a run on the track.
- The hurt read-out names a piece of his machine when it hurt him ("Knocked out in your cannon.").

## The pieces (server/machine.py)

Each piece acts on Boop's body points, not on his centre only. A piece that pushes harder on one side squeezes him. So a violent machine hurts him through the same crush and tear rules as a hard landing. Gear matters as before.

Ground pieces:
- Bounce pad: throws him on along its arrow. Free.
- Spring: kicks him up. Free.
- Ramp: he slides into it and leaves at its lip angle, a little faster.
- Fan: a column of air lifts him to its top.
- Trampoline: catches a fall softly and bounces him on.
- Rollers (strange): two rubber rollers squeeze him flat and shoot him on.

Air pieces (on a post):
- Balloons: he grabs them, and they carry him up for some seconds.
- Rocket ring: straps a rocket on him that burns along its arrow.
- Cannon: catches him, holds him, fires him along its arrow.
- Stretcher (strange): grabs his front, pulls him long, then lets go: the snap flings him.
- Whirler (strange): an arm grabs him, spins him round, and lets go along its arrow.

Each piece acts one time in a run, then goes dark. Order and spacing matter: a pad under his flight does nothing, a fan behind his landing does nothing, a cannon that he misses does nothing, and a Mega fan can lift him so high that the fall knocks him out.

## Numbers from the real sim (native core, this PC)

New player, sling, no pieces: pull 0.7 at 45 degrees lands at 32 m ($9 + $1 air). A full pull at 40 degrees flies 53 m and knocks him out (the gauge's hurt zone shows this).

First pieces, pull 0.7 at 45 degrees (one piece each, at the first landing):
- Bounce pad at 20 m: 46 m. Bounce pad and spring: 63 m.
- Ramp: 56 m. Trampoline: 47 m. Fan (after its fix): 46 m.
- Balloons: 55 m. Rocket ring: 125 m. Cannon: 107 m. Rollers: 72 m. Stretcher: 124 m. Whirler: 106 m.

Late machine (all pieces at Mega, full gear, a chain grown along his path): one Mega rocket flies 477 m. Two rockets fly 1.2 km. Ten pieces (rockets, cannons, whirlers, stretchers) fly 3.3 to 3.5 km. Some chains knock him out or tear a limb: a cannon catch at 35 m/s is violent.

## On the page (real Chrome, this PC's GPU)

A script played as a new player: stage 1 (9 m, clear), then "Your Track" from the card. The kicker at 19.5 m: 46 m, +$27. The spring after his landing: 58 m. One more length of track and a ramp from the Shop ($42 of $107). The ramp after his landing: 81 m. A stronger pull flew over the kicker and landed at 35 m: spacing matters. The machine and the money stay after a reload. Pictures: `.local/lab/machine-1/r5` and `r6`.

## Old rules that this change breaks on purpose

- The Far Field's name, its yard pieces and its pay in bands (tests/server/test_range_far.py, test_range_economy.py "the field pays in bands"): the field is his track now, with no yard pieces and pay by distance.
- The field opens from the start (test_range_economy.py "the viaduct is stage seven", the dream item timing, the pose and Greenhouse journeys): the economy sim flies the field from its first run now and earns faster.
- The yard's pieces are gone, so the Zip Rail flight, the crew flight and the core-vs-NumPy flight are other flights now. The crew test's flight meets no catcher, and the core-vs-NumPy top speeds differ by 0.76 m/s (the limit is 0.5).

## Shared files changed

`server/range_world.py`, `range_progress.py`, `range_flight.py`, `toy_backend.py`, `range_readout.py`. `client/src/range_mode.js`, `range_shop.js`, `protocol.js`, `hurt_readout.js`, `range_look/ui_css.js`, `range_flight_view.js`, `range_flight_ui.js`.

## Tests that fail on purpose

- 17 server tests in `test_range_economy.py` and `test_range_far.py`, for the reasons above.
- 2 tests in `tests/e2e/test_range_logic.mjs`: the Shop's class order now starts with "Machine".

## Not done yet

- The balance is a first pass. A full run of the economy for the machine is not done.
- Pieces sit in one lane: no stacking in depth.
- No mark shows where his first landing will be. The player finds it by a run.
- The breakable pieces of `wreck-1` can go into `server/machine.py` PIECES as new keys with their own act (the tray, the Shop and the save take any key).
