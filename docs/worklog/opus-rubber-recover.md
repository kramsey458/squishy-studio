# Worklog: Rubber gets up late after a full-charge throw (branch `rubber-recover`)

The oldest measured failure a player can see:
`tests/server/test_recovery.py::test_material_recovery_after_full_charge_bowling_and_flat_drops`
failed on main for Rubber with 1.833 s against a limit of 1.5 s.

## What the measure counts

The failing value is `head_up_s`: the time until Boop's head is back above 50 % of its standing
height and stays there (S8, the get-up). It is not the shape measure. His shape (`shape_back_s`,
the Kabsch RMS under 5 %) was back in 0.90 s on main, inside its limit of 1.0 s. The measure
counts what it says: he lies on the floor until 1.83 s. The cause is in the body.

## The cause

A trace of the test's own scenario (Rubber, seed 1, the core off), times after the impact:

| time | what happens |
|---|---|
| 0.00 s | the bowling ball hits him: a stun of 0.22 s (Rubber's stun cap) |
| 0.08 s | he hits the back wall. Rubber's bounce (restitution 0.80) throws him up and over: the head goes to 179 % of its standing height |
| 0.36 s | the stun ends in mid-air |
| 0.78 s | he lands half upright (the up axis at 63 degrees, the head at 53 %), and the floor get-up starts |
| 0.81 s | the landing counts as a new hit: a stun of 0.22 s, and a daze of 0.48 s from the moderate floor hit (above 3.2 N s). The daze had no material cap, and the mood makes a daze a limp stun |
| 0.83 to 1.33 s | limp for 0.48 s: he falls onto his front (the head at 11 %) |
| 1.36 to 1.83 s | the get-up from lying, at its top pace (fear 0.66), until the head passes 50 % |

Why Rubber and not the others: his stun is the shortest (0.22 s) and his bounce the highest, so
his stun ends before he lands. Gummy (stun cap 2.50 s) and Dough (3.40 s) are still stunned when
they land, and the old rule "secondary floor landings during an active stun do not reset the
stun" covers them. Rubber's limit (1.5 s) is also the tightest (Jelly 2.5 s, Gummy 4.0 s, Dough
10.0 s).

Two experiments proved it. With the daze capped to 0.22 s, the head is up at about 1.61 s: still
late, because the landing is also a hard floor hit (6 N s or more). With no stun at all on that
landing, he catches himself and stands: the head stays above 50 % after the landing.

## The repair (`server/toy_backend.py`)

1. One flight, one stun. A hard hit starts a flight (`BoopMood.hit_flight`). The floor landings
   of that flight below 7 m/s are part of the hit: no new stun and no daze, also after the stun is
   over. The flight ends after 0.25 s on a support without a break (`FLIGHT_GROUND_S`), or in the
   hand. This extends the old rule from "during the stun" to "during the flight".
2. The daze of a moderate impact keeps the material's stun cap (`_impact_daze_s`). Before, a slap
   or a floor landing could daze Rubber for up to 2.5 s although his stun cap is 0.22 s. Jelly
   changes only for dazes above its cap (0.95 s). Gummy and Dough do not change (their caps are
   above the curve).
3. In a hit's flight, a new floor get-up starts only when the landing is absorbed: the core speed
   under 0.85 m/s (`SCRAMBLE_START_SPEED`, the limit of the standing balance too). The get-up's
   stage schedule starts from lying. With repair 1 alone, it started at the first touch, Rubber's
   rebound popped him up to 83 % ahead of the schedule, and the schedule pulled him back down to
   65 % (a visible sag). The bent crouch then gave a shape error of 5.2 % at 1.12 s: the shape
   time went to 1.133 s, over its limit. With repair 3, he lands, squashes, and the standing
   balance takes him straight up.

A dead end: the get-up's schedule that skips forward to his tilt, or that never tilts him back
(the lower step limit 0 in place of -0.25), makes the calm get-up from lying much faster: gate 3
(`test_gate3_floor_scramble_gummy_and_rubber`, 60 % height in 0.80 s or more) went to 0.48 s for
Gummy and Rubber. The schedule's brake is part of the designed get-up, so it stays.

## The numbers (the test's scenarios, seed 1, the core off)

| material, scenario | head up, main | head up, now | shape back, main | shape back, now | limit (head, shape) |
|---|---|---|---|---|---|
| Rubber, full charge | 1.833 s | 0.883 s | 0.900 s | 0.900 s | 1.5 s, 1.0 s |
| Rubber, flat on back | 1.033 s | 1.100 s | 0.467 s | 0.483 s | 1.5 s, 1.0 s |
| Rubber, flat on face | 1.450 s | 1.117 s | 0.467 s | 0.317 s | 1.5 s, 1.0 s |

Jelly, Gummy and Dough: all 9 cells give the same numbers as main (head, shape, volume,
thickness, silhouette). Gate 3 (the calm get-up from lying): the same as main (Gummy 0.867 s,
Rubber 0.817 s, Jelly 0.950 s). Rubber's volume after the full charge is back in 1.183 s (main
1.383 s). His silhouette at 10.5 s is 0.85 of the rest silhouette (main 0.98, limit 0.70): he now
stands up in the direction he landed in, where the floor get-up turned him to the camera.

## Pictures (the page, the real GPU)

The page in a test Chrome with a window (ANGLE D3D11 on the PC's GPU), Rubber, the start room,
the test's camera, main against this branch, a picture at fixed ticks after the impact:

- A long slingshot pull at his chest: he flies to the right wall and lands on his feet about 0.9 s
  after the impact. On main he buckles against the wall at 1.1 s and then stands again. On this
  branch he lands and stays upright.
- A full-charge still hold: on the page the ball knocks him down where he stands, with no flight.
  Main and this branch look the same (no flight landing, so the change does not act). The test's
  flight (the back wall, then over) comes from the test's own pointer timing, which the page's
  input delay does not repeat.

## Checks

- The server suite with the core off: 414 pass, 2 skipped, 1 fail: `test_soak.py::
  test_free_mode_memory_soak` (38 ticks in 2 s, the gate is 50). It fails on this PC on main too.
- The server suite with the compiled core: 415 pass, 2 skipped. The same Python runs on both
  paths and on the page, so the bits stay the same: no kernel changed.
- The Node tests: 372 pass.
