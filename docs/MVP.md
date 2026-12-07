# The MVP: one loop that is fun

Status: draft 8 of 2026-12-07. It has big dawg's review, the owner's decision
that the play room pays no money, and the owner's core identity of the Range. This page is the plan of record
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
hear it, feel it). On the Range the answer pays, the pay opens a new way to
play or a longer flight, again. In the room nothing pays: the answer of the
body is the whole reward. Everything else serves this, or waits.

## Two features

The owner, 2026-12-07: "I do want 2 features though, the range and a 'play'
room like we have now". And: "play room is 0 money, just vibes and
experimenting and exploiting limits of the system, Range carries all pay and
progress".

| Feature | What it is | Its job |
|---|---|---|
| **The play room** | the room as it is now: Boop, the Hand, the tools, the props, the materials | free play with the body: vibes, experiments and the limits of the system. It pays no money and has no ranks, goals, shop or money display |
| **The Range** | the right wall opens on levels: launch Boop from a start to hit a target or to break a barrier with enough force, and keep him whole | the game: levels, the shop, gear and power. It carries all pay and all progress |

They are one world with one Boop and one door between them (the right wall).
The wallet lives on the Range. What the player buys or unlocks there works in
the room too. Every tool, prop and material of the room is free from the
start. The MVP has
these two features and no third one.

## The Range: its core identity

The owner's words, 2026-12-07, recorded in full. This is the identity of the
Range. Where another part of the plan disagrees, this section wins.

> "range game like where you try to laucnh boop from a starting point via a
> few mechanisms (player can choose) and the goal is to hit a target/break
> through a barrier with enough force without killing boop or dismembering
> him. can buy items like helmet, kneepads, etc to improve boops durability
> so he can withstand a higher force threshold. player skill and fun element
> when trying to optimize strategy to launch boop and hit level goal. too
> hard and he just dies. too weak and you dont reach the target. like the
> game learn to fly. player needs to calibrate force and physics used for
> boop to reach stated goal for level. range will have custom tailored
> levels where you have to launch boop to a variety of increasingly
> difficult targets while using the shop and money mechanic for player
> progression and power growth."

The same thing as rules:

1. **Levels.** The Range is a row of levels made by hand, each harder than
   the last. A level has a start, a stated goal and a layout.
2. **The goal.** Hit a target, or break through a barrier. A barrier breaks
   at a force in newtons. The level states it.
3. **The launch.** The player picks one of a few launch mechanisms and sets
   it (pull, angle, power). In the air the body still acts: spread, tuck,
   which part hits first.
4. **The window.** Too weak: Boop does not reach the target or does not
   break the barrier. Too hard: Boop dies or loses a limb. The run counts
   only if the goal is met and Boop is whole. The skill is to calibrate the
   force and the physics into that window.
5. **Durability.** Each body part takes a peak force up to a limit. Gear from
   the shop (a helmet, kneepads and more) raises the limit of the part that
   it covers. More durability lets Boop hit harder, so harder barriers open.
6. **Money and the shop.** A cleared level pays. The money buys gear
   (durability) and power (stronger and new mechanisms). This is the
   progression: power growth against harder levels.
7. **The model** is the classic launch game that the owner named: short
   runs, an instant retry, a buy that shows on the next run. Only ideas
   carry over, never names, art, text or tables.

How the first slice is built is in `docs/RANGE.md`, the design of record
after two rounds of discussion between the orchestrator and big dawg.

The orchestrator's readings (the owner can change each one):

- A failed run costs nothing: every launch pays, the retry is instant and a
  buy is never taken away. Only a whole Boop clears a stage.
- "Dies" is a knock-out in Boop's own style, with no gore. A lost limb pops
  off and is back on the next run.
- The goal's need and Boop's limit show as meters on the barrier and at the
  edge of the screen, never as text over the play space.
- Distance for its own sake is no longer the goal. It can come back later as
  an endless level.
- Gear is worn on the body, so the wardrobe of lane 4 and the gear of the
  shop are one system in the end.

## What the MVP is

One web page for a desktop browser (the owner, 2026-12-07: "dont worry about
phone for now its a waste of resources"), where a new player with no help has fun for 10
minutes and wants one more run. Stand-in physics, labelled as such.

| # | Part | State |
|---|---|---|
| 1 | The room: Hand (grab, throw), Slap, Nail and stretch, three props with a slingshot throw, four materials, a body that gets up again | live |
| 2 | The Range, slice 1 (`docs/RANGE.md`): a Stunt Track of six rigs made by hand that ends in the Big Wall, the Sling and the Spring Cannon, a helmet, kneepads and a chest pad in two tiers each, the crush and tear limits of each body part with a knock-out or a limb pop above them, pay on every launch, a run card of three items | live (2026-12-07, build `web-preview-bcff61048f32`) |
| 3 | One wallet, on the Range only. The next buy is one tap on the run card. The room pays nothing and shows no money | live (2026-12-07, build `web-preview-bcff61048f32`) |
| 4 | A clean screen: no text and no numbers over the play space | live (2026-12-07, build `web-preview-bcff61048f32`) |
| 5 | A clean sound: crisp, tied to contact, with a budget against spam | live (2026-12-07, build `web-preview-bcff61048f32`) |
| 6 | A first-play guide of three steps, and a save that survives a reload | live |
| 7 | The room with no felt caps: every tool and prop goes far past sane force and speed, with one very high safety limit (the owner: "the absurdity is the fun") | live (2026-12-07, build `web-preview-bcff61048f32`) |
| 8 | The room builder: a room size set by the player with a smooth side scroll, and placed pieces (walls, pegs, spikes, bouncy pads, fans), all free and saved | live (2026-12-07, build `web-preview-bcff61048f32`) |
| 9 | Size and strength in the room (the owner: "i want some ability to scale/control the size and magnitude of forces for like fans ... also aiming in a 3d space is hard sometimes and it misses boop"): a size grip on each placed piece, a strength arrow on each fan and pad, a size slider for each thrown prop (a marble to a boulder), and an aim line that is the path of the prop, with throws that hit a moving Boop | built on branch `room-tune` (2026-12-07), not joined (`docs/worklog/room-tune.md`) |

The limb switch is in the build as it is (off by default). It gets no more
work before the MVP. It joins only if it joins with no conflict.

The Range carries all pay and all progress (the owner's decision, above). The
room's pay, pops, ranks, goals, strip and shop row come out of the build. The
quiet money display (motes to the pill, a log at the side) moves to the Range.

## Done means

1. A scripted new player on the Range: clears the first levels in about 10
   minutes, the next buy is never more than 3 runs away, and each buy shows
   on the next run (a harder hit that Boop survives, or a stronger launch).
   On each level a launch that is too weak fails the goal, and a launch that
   is too hard knocks Boop out or costs a limb. Both are tested.
2. The page loads with 0 console errors at 1280x720 and 1920x1080, and
   holds 60 frames a second on the stand-in.
3. The tests pass on a clean export.
4. Default settings: no text node appears over the play space in play, and the
   sound budget holds.
5. The owner plays it and says that it is fun. Only he can give
   this one. His notes then make the next list.

## Not in the MVP

Recorded where it was measured, and parked. No session works on these now.

- Fine gates that failed or were not measured: recovery times for each seed,
  the Range's energy and centring gates, room fairness of pay, the held
  stretch on a phone, Boop's size percent on an upright phone.
- Wording polish from blind readers, stills, reels, Safari and Firefox runs by
  script.
- The Range after slice 1: more levels, more mechanisms, more gear, a full
  shop, an endless distance level, puff, fills, pads, vents, feats, trials.
- More feats, more goals, more tools, more toys.
- The experimental views (behind Boop, Boop's eyes).
- The face, the mind, the voice, muscles, tearing as a milestone.

## Lanes

Four lanes. A new lane needs the owner's word.

| Lane | What | Who | Rule |
|---|---|---|---|
| 1. The MVP line | parts 2 to 5, joined on one branch, live at each join | Claude sessions, the orchestrator joins and checks | at most four sessions at once (the room builder came by the owner's word) |
| 2. Real physics | M1 on the real solver; the real solver in the browser, the wall hit first | the M1 session; big dawg | runs in the background, never blocks lane 1, costs the orchestrator only the reading of reports. No second Range screen before the owner has played slice 1 |
| 3. Training | the night ladder | big dawg owns it | the GPU when nothing higher needs it |
| 4. Clothes on Boop | a first proof on the real solver: garments of our own on Boop, three scenes, measured (the owner asked, 2026-12-07) | big dawg | background, never blocks lane 1. The wardrobe for the player comes after the proof and after the MVP |

## Rules that keep it tight

1. The 10-minute test for any piece of work: would a new player notice it in
   the first 10 minutes? If not, record it and park it.
2. One owner for each part, one integration branch, one live page.
3. A gate is never changed and never hidden. A fine gate that fails is
   recorded as failed and parked.
4. A new idea goes on the list "After the MVP". It does not become a session,
   unless the owner asks for it.
5. Checks at a join: tests on a clean export, 0 console errors, one look at
   the desktop screen, one live check. No phone checks for now. Nothing more.
6. A report to the owner says what he can play, what changed in the feel, and
   what failed. No gate tables.
7. Each brief answers one question first: does this make Boop's body more fun
   in the MVP before the owner's next play? If not, the work is parked. A
   free agent is not a reason to start work.

## Order from here

The Range is half of the essence, so it waits for nothing.

1. Join the Range, slice 1, and the sound, each as soon as it is ready. Put
   it live. The join that has both is the MVP candidate.
2. The room with no money (pay, pops, ranks, goals and the strip removed,
   every toy free) joins when it is ready and clean. It is never a condition
   for step 1.
   The room with no felt caps and the room builder (parts 7 and 8, asked by
   the owner) join the same way, each when ready.
3. One feel pass on the live candidate at 1280x720, by script: the time from
   the stop of a run to the next launch is 3 seconds or less, a buy shows on
   the next run, and no text is over the play space.
4. The owner plays. His notes decide what comes next.

## After the MVP (candidates, in this order unless the owner's notes say otherwise)

1. The Range, slice 2: the next levels, mechanisms and gear.
2. The real solver under the game (M1), and the Range on it.
3. The owner's phone and Safari, checked by script.
4. Everything in "Not in the MVP".
