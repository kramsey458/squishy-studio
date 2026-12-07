# The MVP: one loop that is fun

Status: draft 4 of 2026-12-07, under review. This page is the plan of record
until the MVP is live. `docs/ROADMAP.md` is the long view; where the two
disagree, this page wins.

The owner's words (2026-12-07): "focus less on specifics and more on getting
the core gameplay loop right. we can worry about all the super specifics once
we have something fun to play". And: "we need to keep it clean structured
focused and tight so we can focus on a MVP product instead of wasting time
refining unimportant details. The essence is more important than the
individual parts".

## The essence

Playing with Boop's soft body is the fun. The Range is part of the essence
because it makes that play fun: it gives the body something to do, a
direction and a reason to come back. (The owner, 2026-12-07: "the range is
part of the essence too", and: "the range is to make playing with boop's soft
body fun".)

So the body is the star in the room and on the Range. A launch stretches it,
the flight is its shape in the air, a landing squashes and bounces it, a wall
is something to hit with it. A Range feature that does not make the body more
fun to watch or to handle does not belong in the MVP.

One loop holds it all: touch or launch Boop, the body answers (you see it,
hear it, feel it), the answer pays, the pay opens a new way to play or a
longer flight, again. Everything else serves this, or waits.

## Two features

The owner, 2026-12-07: "I do want 2 features though, the range and a 'play'
room like we have now".

| Feature | What it is | Its job |
|---|---|---|
| **The play room** | the room as it is now: Boop, the Hand, the tools, the props, the materials | free play with the body, with no pressure. The place to try a new toy and to see what the body does |
| **The Range** | the right wall opens: launch, fly, land, break a wall, go farther | the game: runs, pay, upgrades, walls. It gives the play a direction |

They are one world with one Boop, one wallet and one door between them (the
right wall). What the player buys or unlocks works in both. The MVP has
these two features and no third one.

## What the MVP is

One web page, phone first, where a new player with no help has fun for 10
minutes and wants one more run. Stand-in physics, labelled as such.

| # | Part | State |
|---|---|---|
| 1 | The room: Hand (grab, throw), Slap, Nail and stretch, three props with a slingshot throw, four materials, a body that gets up again | live |
| 2 | The Range, slice 1: slingshot launch, glide and dive, bounces, walls 1 to 3 that break at a force in newtons, three upgrade ladders (sling, skin, bounce), the run card with "Again" | in build |
| 3 | One wallet, one row that shows the next buy, one shop | in build |
| 4 | A clean screen: no text and no numbers over the play space | in build |
| 5 | A clean sound: crisp, tied to contact, with a budget against spam | in build |
| 6 | A first-play guide of three steps, and a save that survives a reload | live |

The limb switch is in the build as it is (off by default). It gets no more
work before the MVP.

## Done means

1. A scripted new player on the Range: the next buy is never more than 3 runs
   away, and 3 walls break in about 10 minutes.
2. The page loads with 0 console errors at 390x844, 844x390 and 1280x720, and
   holds 60 frames a second on the stand-in.
3. The tests pass on a clean export.
4. Default settings: no text node appears over the play space in play, and the
   sound budget holds.
5. The owner plays it on his phone and says that it is fun. Only he can give
   this one. His notes then make the next list.

## Not in the MVP

Recorded where it was measured, and parked. No session works on these now.

- Fine gates that failed or were not measured: recovery times for each seed,
  the Range's energy and centring gates, room fairness of pay, the held
  stretch on a phone, Boop's size percent on an upright phone.
- Wording polish from blind readers, stills, reels, Safari and Firefox runs by
  script.
- The Range after slice 1: walls 4 to 9, fills, pads, vents, long sling,
  self-sling, trials, the end.
- More feats, more goals, more tools, more toys.
- The experimental views (behind Boop, Boop's eyes).
- The face, the mind, the voice, muscles, tearing as a milestone.

## Lanes

Three lanes. A new lane needs the owner's word.

| Lane | What | Who | Rule |
|---|---|---|---|
| 1. The MVP line | parts 2 to 5, joined on one branch, live at each join | Claude sessions, the orchestrator joins and checks | at most three sessions at once |
| 2. Real physics | M1 on the real solver; the Range on the real solver in the browser | the M1 session; big dawg | runs in the background, never blocks lane 1, costs the orchestrator only the reading of reports |
| 3. Training | the night ladder | big dawg owns it | the GPU when nothing higher needs it |

## Rules that keep it tight

1. The 10-minute test for any piece of work: would a new player notice it in
   the first 10 minutes? If not, record it and park it.
2. One owner for each part, one integration branch, one live page.
3. A gate is never changed and never hidden. A fine gate that fails is
   recorded as failed and parked.
4. A new idea goes on the list "After the MVP". It does not become a session,
   unless the owner asks for it.
5. Checks at a join: tests on a clean export, 0 console errors, one look at
   the phone screen, one live check. Nothing more.
6. A report to the owner says what he can play, what changed in the feel, and
   what failed. No gate tables.

## Order from here

1. Join the ramp and the limb switch with the compact row and the new money
   display. Put it live.
2. Join the sound. Put it live.
3. Join the Range, slice 1. Put it live. This is the MVP candidate. The Range
   is half of the essence: if a step before it stalls, the Range does not
   wait for it.
4. The owner plays. His notes decide what comes next.

## After the MVP (candidates, in this order unless the owner's notes say otherwise)

1. The Range, slice 2: walls 4 to 6 with their new verbs, then the rest.
2. The real solver under the game (M1), and the Range on it.
3. The owner's phone and Safari, checked by script.
4. Everything in "Not in the MVP".
