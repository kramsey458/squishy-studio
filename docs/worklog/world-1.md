# world-1: a world that grows along the track

Branch `world-1`, from main at a0c053a ("State: breakable things on Your Track are live"). 2026-12-10.

## What it is

Your Track was the same field for kilometres. Now it goes through six places (`server/range_zones.py`). Each place has its own look and its own things that act on Boop's soft body in flight and on landing:

| Place | Where | What it does to him | Its piece |
|---|---|---|---|
| Rooftown | 190-430 m | Tin roofs bounce him on (springy and smooth). A clothesline throws him on and up (+12 m/s at 32 degrees). Chimney smoke lifts him. | Clothesline |
| Skip Lake | 1320-1576 m (the pond of the third lap) | He skips on the water as before. Lily pads bounce him and push him on (+4 m/s). A geyser throws him up. The island and the pier stop him. | Lily pad |
| Thermal Canyon | 1640-2900 m | Red mesas: he lands on top or hits a cliff (a hit hurts). Hot air rises in each gap: spread, he climbs. | Thermal vent |
| Magnet Junkyard | 3200-4700 m | Cranes with magnets pull him off his path, grab him, hold him and fling him up and on (42 m/s). A crusher slams his top half flat and shoots him out (30 m/s). Scrap heaps take him in and roll him onto the top. Tyre stacks bounce him. | Magnet |
| Storm Front | 5800-8600 m | A tailwind (12 m/s), cells of rising and falling air, and lightning rods. A bolt that finds him near a rod's tip kicks him on and up (24 m/s). | Lightning rod |
| Cloud Reef | 10.5-16.5 km | Soft clouds high up. He sinks into one, it holds him like a spring and carries him along at its drift (38-58 m/s). | Cloud |

The places stand on the Far Field's own bands, so the pond, meadow, ice and hills still work under them. Nothing of a place stands in a stretch catcher or in the clear run after it. Only the town's houses stand on the hills (on their top).

## Seen from far, and the first reach

- Far off, each place is a silhouette on the horizon, drawn as if it stood at its own depth. It shows long before he gets there.
- A place that he has not reached sends a beam of light up from its gate.
- The first reach is an event: the beam bursts into fireworks over the gate, rings go out from Boop, sparks trail from him, and the gate's flags and bunting go up. No text in the play space.
- The run card says it: "New place: Rooftown, Skip Lake and Thermal Canyon! New in the Shop: Clothesline, Lily pad, Thermal vent." Before he gets there it says "Something is out there at 1.3 km."
- The place's piece comes into the Shop and the tray only then (`Machine.zones` in the save). He puts it on his track like any piece. The pieces work anywhere on his track.
- Each place tints the sky over it. The storm's sky is dark, with rain.
- A hit on a place's thing names it on the hurt card: "on a canyon wall", "in the crusher".

## Checks

- Played on the built page (Pyodide worker, compiled core) in headless Chrome on the GPU. A low flight (no rail) reached 1.66 km: Rooftown, Skip Lake and Thermal Canyon. A Sky Rail flight reached 10.4 km: five places, with a magnet grab in the junkyard and the storm. Each place gave its event, the card line and the Shop piece. No page error.
- Real time: 60 ticks a second, about 6 ms a tick, on both flights. Two runs of the same flight on main and on this branch differed by noise only.
- The clouds (from 10.5 km) were not reached by a real flight. A test page drew each place, each act and each first reach with no error. The server probe put Boop in each place: each act did what the table says.
- Server tests: 9 fail, and the same 9 fail on main (far-field medals, web bundle data, economy, two open-range cases, one pop, thirty room pieces, the memory soak, and an import check with no numpy).
- In some pictures of the far flight the Settings panel is open. The driver sent the key "s" for the brace, and "s" also opens Settings. This came from the driver, not from this branch.

## Open

- On main, each Sky Rail flight with the second pads breaks both legs at about 1.4 km ("a hit"), with or without this branch. The flights here used the top pads to get past it.
- The clouds are only seen on the test page and in the probe.
- Not done: a place's things on the map strip of the tray, and glass windows in Rooftown that break.
