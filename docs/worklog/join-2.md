# join-2: the three new things of Your Track, played together

Branch `join-2`, from main at 7074f26 (build web-preview-c2537d743742). 2026-12-10.

Main joined three branches today: stacking powers on the track (track-picks-1), wires between
pieces (contraption-1) and a world along the track (world-1). Nobody had played them together.
This session played the joined build as a new player and fixed what broke where they meet.

## How it was played

The built preview, in headless Chrome on the real GPU, one page held open by a scratch driver.
The driver clicked and dragged like a player: the tray, the shop, the plugs, the pan buttons. It
used the launch hook for the shots, and it edited the save only to give powers and money.

1. A new save: the room, the Range, stage 1, one launch. The card offers Your Track (Space).
2. Your Track: the first launch passed the 25 m flag. The first pick showed (Padded, Helium, Kaboom).
3. Bought a seesaw and a weight in the shop. Put them down with a click, wired them with a drag.
   He landed in the cup, the spark dropped the weight, the plank threw him: 90 m and two picks.
4. The same chain with Lead, Echo, Pinball and Overdrive: 186 m, no page error.
5. A cannon flight with glide: 5.49 km through Rooftown, Skip Lake, Thermal Canyon and the Magnet
   Junkyard. Each first reach gave its fireworks. The card named the four places and the four new
   shop pieces. A flight that long passes eleven flags: eleven picks in a row.
6. The build view in Rooftown: houses, flags, the player's pieces.
7. A clothesline wired to a weight. Glass, crates and barrels with Kaboom and Smash Rush: $15
   smashed, a pick from the smash marks.
8. Stage 1 and a Run after Your Track: no flag, wire or track power shows there. Back on Your Track
   the powers, pieces and wires are as they were.
9. Save and reload three times: pieces, wires, powers, places and the track length stay.

## What was broken where they meet, and is fixed

| Fault | Cause | Fix |
|---|---|---|
| The 380 m gold flag stood inside a Rooftown house. The 3.5 km flag stood inside a junk heap. | The flags (picks) and the places (world) were made apart. | `server/range_zones.py` SOLIDS and `stand_top`: the server sends each flag's base (`tpicks.mark_h`). The flag stands on the roof. |
| A piece could go inside a house, a heap or a mesa. He never reaches it there. | The placing rule did not know the places. | `Machine.fits` and the page's `pieceFits` refuse such a spot (the ghost is red). `Machine.trim` drops such a piece from an old save. |
| A wire from a place's piece (Clothesline, Lily pad, Thermal vent, Magnet, Lightning rod, Cloud) never sparked. The plug and the wire showed. | The places' pieces act in `ZoneRun`. The machine never knew that they went off. | `ZoneRun` notes each act of a piece of his own. `range_world` sends its sparks. Played: the clothesline's spark drops the weight. |
| Pick card: "Try it with a Balloons". | One article for each piece name. | No "a" before a plural name. |
| Stage 1 card: "Hit the wall over the door above the door." | The lintel's name already says where it is. | "Hit the wall over the door." |

Checks: `tests/server/test_machine.py` and `tests/server/test_track_picks.py` pass. No other suite
was run.

## Seen and not changed

- The powers do not act on the places' pieces on his track. Overdrive, Pinball and Echo boost only
  the machine's pieces.
- A wire drag made right after a zoom, while the view still moved, made no wire one time. Two more
  drags in the same place made the wire. Not found again.

## Not done

- Town windows that break. The houses are solid boxes in `server/range_zones.py`. Windows that
  break need glass in the block world (`server/wreck.py`) in front of each house face, and its pay.
  That is more than a quick change.
- Not played: Storm Front and Cloud Reef, a magnet or a crusher on a slow flight, a zone piece
  other than the clothesline, the Zip line and the Conveyor with powers.

Pictures: `.local/lab/join-2/` of the main checkout (not tracked). Look first at
`g02_spring_over_house.png` (the 380 m flag on the roof, a spring refused over the house) and
`f05_spark_2.png` (the clothesline's spark ran, the weight drops).
